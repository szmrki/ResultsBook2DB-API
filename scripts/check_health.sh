#!/bin/bash
# 死活監視スクリプト
# API・MCP サーバーの応答を確認し、落ちたときと復旧したときに Slack へ通知する。
# 本番サーバーの cron から定期的に実行する（サーバー自体の停止は検知できない）。
#
# 使い方:
#   ./scripts/check_health.sh
#
# cron の登録例（crontab -e で追記。5分ごとに実行し、出力をログに残す）:
#   */5 * * * * /path/to/rb2db-api/scripts/check_health.sh >> $HOME/.local/state/rb2db/health.log 2>&1
#   （ログの置き場所は状態ファイルと同じ。先に mkdir -p ~/.local/state/rb2db で作っておく）
#
# 通知先（.env に書く）:
#   SLACK_ALERT_WEBHOOK_URL  障害通知用。未設定なら SLACK_WEBHOOK_URL を使う

# -u: 未定義の変数を使ったらエラーにする
# update_db.sh と違い -e は付けない。curl の失敗こそ検知したいので、そこで終了させないため。
set -u

# ── 設定 ────────────────────────────────────────────────────────
RETRIES=3        # この回数続けて失敗したら「落ちている」とみなす（再起動中の誤報を防ぐ）
RETRY_WAIT=10    # 再試行までの待ち時間（秒）
TIMEOUT=10       # 1回の確認で応答を待つ上限（秒）

# cron はホームディレクトリで動くため、スクリプトの場所を基準にリポジトリ直下へ移動する
cd "$(dirname "$0")/.." || exit 1

# 前回の結果を残すファイル。前回と比べて「変化したときだけ」通知するために使う
STATE_DIR="${XDG_STATE_HOME:-$HOME/.local/state}/rb2db"
STATE_FILE="$STATE_DIR/health"
mkdir -p "$STATE_DIR" || exit 1

# ── .env の読み込み ──────────────────────────────────────────────
if [ ! -f ".env" ]; then
    echo "エラー: .envファイルが見つかりません"
    exit 1
fi
source .env

WEBHOOK_URL="${SLACK_ALERT_WEBHOOK_URL:-${SLACK_WEBHOOK_URL:-}}"
if [ -z "$WEBHOOK_URL" ]; then
    echo "エラー: SLACK_ALERT_WEBHOOK_URL も SLACK_WEBHOOK_URL も設定されていません"
    exit 1
fi

# ── 関数 ────────────────────────────────────────────────────────

# URL の HTTP ステータスコードを出力する。接続できなければ 000 になる。
# 引数: $1 = URL
http_code() {
    curl -s -o /dev/null -m "$TIMEOUT" -w "%{http_code}" "$1"
}

# API が正常なら成功（0）を返す。
# "/" は DB が落ちていても 200 を返すので、DB を読むエンドポイントで確かめる。
api_ok() {
    [ "$(http_code 'http://127.0.0.1:8000/v1/md/events?limit=1')" = "200" ] &&
        [ "$(http_code 'http://127.0.0.1:8000/v1/four/events?limit=1')" = "200" ]
}

# MCP サーバーが正常なら成功（0）を返す。
# MCP は普通の GET を 406 などで断るが、それは動いている証拠。
# 接続できない（000）か、サーバー内部のエラー（5xx）のときだけ異常とみなす。
mcp_ok() {
    local code
    code=$(http_code 'http://127.0.0.1:8100/mcp')
    [ "$code" != "000" ] && [ "$code" -lt 500 ]
}

# 確認用の関数を最大 RETRIES 回試し、一度でも成功すれば成功（0）を返す。
# 引数: $1 = 関数名（api_ok または mcp_ok）
check_with_retry() {
    local i
    for ((i = 1; i <= RETRIES; i++)); do
        "$1" && return 0
        # 最後の1回のあとは待たない
        [ "$i" -lt "$RETRIES" ] && sleep "$RETRY_WAIT"
    done
    return 1
}

# Slack に投稿する。-f を付けると、HTTP エラーのときも curl が失敗を返す。
# 引数: $1 = 本文（JSON に埋め込むので、" と \ は含めないこと）
post_to_slack() {
    curl -sf -o /dev/null -m 10 -H "Content-Type: application/json" \
        -d "{\"text\": \"$1\"}" "$WEBHOOK_URL"
}

# ── 確認 ────────────────────────────────────────────────────────
DOWN=()    # 落ちているサービス名をためる配列
check_with_retry api_ok || DOWN+=("API")
check_with_retry mcp_ok || DOWN+=("MCP")

# 今回の状態を1行の文字列にする（例: "ok" / "down: API MCP"）
if [ "${#DOWN[@]}" -eq 0 ]; then
    CURRENT="ok"
else
    CURRENT="down: ${DOWN[*]}"
fi

# 初回は前回の記録がないので "ok" とみなす（正常なら何も通知しない）
PREVIOUS="ok"
[ -f "$STATE_FILE" ] && PREVIOUS=$(<"$STATE_FILE")

# ── 通知 ────────────────────────────────────────────────────────
# 前回と同じなら何もしない（落ちている間、5分ごとに通知が続くのを防ぐ）
if [ "$CURRENT" = "$PREVIOUS" ]; then
    exit 0
fi

if [ "$CURRENT" = "ok" ]; then
    MESSAGE=":white_check_mark: rb2db が復旧しました"
else
    MESSAGE=":rotating_light: rb2db が応答していません（${DOWN[*]}）。サーバーで docker compose ps -a を確認してください"
fi

echo "$(date '+%F %T') ${PREVIOUS} -> ${CURRENT}"

# 通知に成功したときだけ状態を更新する。失敗したら次回の実行でもう一度通知を試みる。
if post_to_slack "$MESSAGE"; then
    echo "$CURRENT" > "$STATE_FILE"
else
    echo "$(date '+%F %T') Slack への通知に失敗しました（次回に再試行します）"
    exit 1
fi
