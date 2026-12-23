"""
SQLAlchemy ORMモデル定義。
DBの各テーブルをPythonクラスとして表現する。

テーブル構造:
    events（大会）
      ├── games（試合）
      │     ├── ends（エンド）
      │     │     └── shots（投球）
      │     │           └── stones（ストーン座標）
      │     └── lsds（LSD記録）
      ├── standings（大会順位）
      └── rosters（出場選手）

md DB / four DB は同じ8テーブル構成を共有。
DB 間で列が異なるカラム（片方のみ保持、他方は NULL）:
    - ends.is_power_play  … md のみ使用
    - stones.shot_order   … md / four とも保持（WMDCC2016 は全行、ほかは記録漏れの行だけ NULL）
    - rosters.gender      … md のみ
    - rosters.position / is_skip / is_vice … four のみ

261106 DB（ResultsBook2DB v1.7.0）で md / four とも次の列が増えた:
    - events.start_date / end_date
    - games.date / start_time / stage_type / stage / group_name / sheet
    - shots.notes
    - lsds.turn
"""

from sqlalchemy import Column, Float, ForeignKey, Integer, String
from sqlalchemy.orm import Mapped, relationship

# database.py で定義した Base（ORMモデルの基底クラス）をインポート
# すべてのモデルはこの Base を継承することで SQLAlchemy に認識される
from app.database import Base


class Event(Base):
    """大会テーブル（最上位）。

    Attributes:
        id: 大会ID（主キー、自動採番）
        name: 大会コード（例: WMDCC2023）、重複不可
        year: 開催年
        start_date: 開始日（"YYYY-MM-DD"、最初の試合の日付）
        end_date: 終了日（"YYYY-MM-DD"、最後の試合の日付）
        category: カテゴリ（MD / Men / Women / Junior Men / Junior Women）
        games: この大会に属する試合一覧（relationship）
    """

    # SQLAlchemy に対応するテーブル名を指定
    __tablename__ = "events"

    id = Column(Integer, primary_key=True, autoincrement=True)
    name = Column(String, nullable=False, unique=True)
    year = Column(Integer)
    # 261106 DB で追加。SQLite 側に合わせて文字列で持つ
    # （ISO 形式なので文字列のまま大小比較・範囲指定ができる）
    start_date = Column(String)  # 例: "2026-10-28"
    end_date = Column(String)    # 例: "2026-11-01"
    category = Column(String)
    # 260714 DB で追加。開催地・会場名（どちらも一部 NULL）
    location = Column(String)   # 例: "Aberdeen, Scotland"
    venue = Column(String)      # 例: "Curl Aberdeen"

    # relationship: games テーブルと紐づけ
    #   back_populates="event" → Game モデル側の .event 属性と対応
    #   cascade="all, delete-orphan" → この大会を削除すると配下の試合も連鎖削除
    games: Mapped[list["Game"]] = relationship(
        "Game", back_populates="event", cascade="all, delete-orphan"
    )
    # standings / rosters は大会に直接ぶら下がる（games を経由しない）
    standings: Mapped[list["Standing"]] = relationship(
        "Standing", back_populates="event", cascade="all, delete-orphan"
    )
    rosters: Mapped[list["Roster"]] = relationship(
        "Roster", back_populates="event", cascade="all, delete-orphan"
    )


class Game(Base):
    """試合テーブル。1試合のサマリーを格納。

    team_red / team_yellow はストーンの色に対応（チームの所属カラー）。

    Attributes:
        id: 試合ID（主キー）
        event_id: 所属大会ID（events.id への外部キー）
        page: ソース元スコアシートのページ番号
        date: 試合日（"YYYY-MM-DD"）
        start_time: 開始時刻（"HH:MM"、開催地の現地時刻）
        stage_type: ステージの分類（round_robin / playoff / relegation / other）
        stage: ステージ名（Results Book の表記のまま。例: "Round Robin Session 1"）
        group_name: グループ名（例: "A"。グループ分けの無い大会は NULL）
        sheet: シート名（例: "A"。NULL あり）
        team_red: レッドストーン側チーム名（例: JPN - Japan）
        team_yellow: イエローストーン側チーム名
        final_score_red: レッド側最終スコア
        final_score_yellow: イエロー側最終スコア
        event: 所属大会オブジェクト（relationship）
        ends: この試合のエンド一覧（relationship）
        lsds: この試合のLSD記録一覧（relationship）
    """

    __tablename__ = "games"

    id = Column(Integer, primary_key=True, autoincrement=True)
    # ForeignKey("events.id") → events テーブルの id カラムを参照
    # ondelete="CASCADE"      → DB側でも連鎖削除を有効化
    # index=True → 親IDで子を絞り込むクエリ（games?event_id=...）を高速化する
    #   PostgreSQL は FK 制約を張っても参照側に自動でインデックスを作らないため明示する
    event_id = Column(
        Integer, ForeignKey("events.id", ondelete="CASCADE"), index=True
    )
    page = Column(Integer)
    # 261106 DB で追加。試合の日時とステージ（Game Results の見出しから取得）
    date = Column(String)        # 例: "2026-10-28"
    start_time = Column(String)  # 例: "14:00"
    # stage は表記ゆれ（"Semi-final" / "SEMIFINAL" など）があるため、
    # 集計では方式によらない4分類の stage_type を使う
    stage_type = Column(String)
    stage = Column(String)
    group_name = Column(String)  # NULL が多い（グループ分けのある大会のみ）
    sheet = Column(String)       # NULL あり
    team_red = Column(String)
    team_yellow = Column(String)
    final_score_red = Column(Integer)
    final_score_yellow = Column(Integer)

    # 親テーブル（events）への参照
    event: Mapped["Event"] = relationship("Event", back_populates="games")
    # 子テーブル（ends / lsds）への参照
    ends: Mapped[list["End"]] = relationship(
        "End", back_populates="game", cascade="all, delete-orphan"
    )
    lsds: Mapped[list["Lsd"]] = relationship(
        "Lsd", back_populates="game", cascade="all, delete-orphan"
    )


class End(Base):
    """エンドテーブル。エンドごとのスコアとハンマー情報を格納。

    通常は1試合8〜10エンド。延長は理論上何エンドでも続く（既存データでは最大12エンド）。

    Attributes:
        id: エンドID（主キー）
        game_id: 所属試合ID（games.id への外部キー）
        page: ソース元ページ番号
        number: エンド番号（1〜）
        color_hammer: ハンマー保持チームのストーン色（"red" / "yellow"）
        score_red: そのエンドのレッド得点
        score_yellow: そのエンドのイエロー得点
        is_power_play: パワープレイフラグ（1=ON, 0=OFF）。md DB のみ使用、four DB では NULL
        game: 所属試合オブジェクト（relationship）
        shots: このエンドの投球一覧（relationship）
    """

    __tablename__ = "ends"

    id = Column(Integer, primary_key=True, autoincrement=True)
    # index=True → ends?game_id=... での絞り込みを高速化
    game_id = Column(
        Integer, ForeignKey("games.id", ondelete="CASCADE"), index=True
    )
    page = Column(Integer)
    number = Column(Integer)
    color_hammer = Column(String)
    score_red = Column(Integer)
    score_yellow = Column(Integer)
    # md DB 専用カラム。four DB では常に NULL のため nullable（デフォルト）のまま
    is_power_play = Column(Integer)

    game: Mapped["Game"] = relationship("Game", back_populates="ends")
    shots: Mapped[list["Shot"]] = relationship(
        "Shot", back_populates="end", cascade="all, delete-orphan"
    )


class Shot(Base):
    """投球テーブル。1エンドにつき最大16投（md は最大10投）の投球データを格納。

    md では、エンド開始時の事前配置ストーンを number=0 の行として持つ。
    投球ではないので、その行の color / team / player_name / type / turn /
    percent_score はすべて NULL。four には number=0 の行は無い。

    Attributes:
        id: 投球ID（主キー）
        end_id: 所属エンドID（ends.id への外部キー）
        number: 投球番号（four: 1〜16 / md: 1〜10）。md の 0 は事前配置ストーン
        color: 投球チームのストーン色（"red" / "yellow"）
        team: チーム名（略称）
        player_name: 投球選手名（NULL あり）
        type: ショットタイプ（Draw / Guard / Take-out など、NULL あり）
        turn: ターン方向（"cw"=時計回り / "ccw"=反時計回り）
        percent_score: 成功率スコア（0, 25, 50, 75,100）
        notes: 投球の注記（例: "Time-out" / "Measurement"）。Results Book の文字列のまま。
            注記の無い投球は NULL
        end: 所属エンドオブジェクト（relationship）
        stones: この投球後のストーン座標一覧（relationship）
    """

    __tablename__ = "shots"

    id = Column(Integer, primary_key=True, autoincrement=True)
    # index=True → shots?end_id=... での絞り込みを高速化（shots は約4.5万行）
    end_id = Column(Integer, ForeignKey("ends.id", ondelete="CASCADE"), index=True)
    number = Column(Integer)
    color = Column(String)
    team = Column(String)
    player_name = Column(String)   # スコアシートのみデータでは NULL
    type = Column(String)          # ショットタイプ（NULL あり）
    turn = Column(String)
    percent_score = Column(Integer)
    # 261106 DB で追加。複数の注記は "; " または空白だけで区切られる（区切りが揺れる）
    notes = Column(String)

    end: Mapped["End"] = relationship("End", back_populates="shots")
    stones: Mapped[list["Stone"]] = relationship(
        "Stone", back_populates="shot", cascade="all, delete-orphan"
    )


class Stone(Base):
    """ストーン座標テーブル。各投球後にシート上に存在する全ストーンの座標を格納。

    1投球につき最大16レコード（シート上に残る全ストーン分）。
    md の shots.number=0 に紐づく行だけは、エンド開始時（事前配置）の盤面を表す。
    座標系は DigitalCurling3 のメートル座標系（シートのセンターラインを原点）。

    Attributes:
        id: ストーンID（主キー）
        shot_id: 対応投球ID（shots.id への外部キー）
        color: ストーンの色（"red" / "yellow"）
        x: 横方向座標（約 -2.24〜+2.26 m）
        y: 縦方向座標（約 31.97〜40.38 m）
        distance_from_center: センター（ティー）からの距離（メートル）
        inhouse: ハウス内フラグ（1=ハウス内, 0=ハウス外）
        insheet: シート内フラグ（1=シート内, 0=シート外）
        shot_order: このストーンが何投目に投げられたかを示す投球順。
            盤面に残る各ストーンの由来投球を保持する。
            md の 0 は事前配置ストーン（投球された石ではない）。
            md / four とも保持する。ただし md の WMDCC2016 は全行が NULL、
            ほかの大会でも記録漏れの行は NULL（把握済み）。
        shot: 対応投球オブジェクト（relationship）
    """

    __tablename__ = "stones"

    id = Column(Integer, primary_key=True, autoincrement=True)
    # index=True → stones?shot_id=... での絞り込みを高速化
    #   stones は約72万行と最大のテーブルなので、未インデックスだと毎回フルスキャンになる
    shot_id = Column(Integer, ForeignKey("shots.id", ondelete="CASCADE"), index=True)
    color = Column(String)
    x = Column(Float)
    y = Column(Float)
    distance_from_center = Column(Float)
    inhouse = Column(Integer)
    insheet = Column(Integer)
    # md / four とも保持するが、WMDCC2016（md）の全行と記録漏れの行は NULL になる（nullable のまま）
    shot_order = Column(Integer)

    shot: Mapped["Shot"] = relationship("Shot", back_populates="stones")


class Lsd(Base):
    """LSD（Last Stone Draw）テーブル。試合前のハンマー権決定投球の記録。

    試合開始前に両チームが行い、ティーに近づけた方がハンマー（後攻）を得る。

    Attributes:
        id: LSD ID（主キー）
        game_id: 対応試合ID（games.id への外部キー）
        team: チーム名
        player_name: 投球選手名
        distance_cm: ティーからの距離（cm、範囲: 0.1〜199.6）
        turn: ターン方向（"cw" / "ccw"）。各チーム1試合につき cw・ccw を1投ずつ
        game: 対応試合オブジェクト（relationship）
    """

    __tablename__ = "lsds"

    id = Column(Integer, primary_key=True, autoincrement=True)
    # index=True → game_id での絞り込みを高速化
    game_id = Column(
        Integer, ForeignKey("games.id", ondelete="CASCADE"), index=True
    )
    team = Column(String)
    player_name = Column(String)
    distance_cm = Column(Float)
    # 261106 DB で追加。今の書式の Results Book には回転の記号が無く、
    # 生成側が行の順（各チーム1行目 cw・2行目 ccw）から決めている
    turn = Column(String)

    game: Mapped["Game"] = relationship("Game", back_populates="lsds")


class Standing(Base):
    """順位テーブル。大会ごとの最終順位表を格納。

    大会に直接ぶら下がる（games を経由しない）。md / four で同一スキーマ。
    1大会につき参加チーム数ぶんの行を持つ。rank は同一大会内で重複しうる（タイあり）。

    Attributes:
        id: 順位ID（主キー、自動採番）
        event_id: 所属大会ID（events.id への外部キー）
        rank: 順位（1〜）
        team: チーム名（国コード略称、例: "SCO"）
        event: 所属大会オブジェクト（relationship）
    """

    __tablename__ = "standings"

    id = Column(Integer, primary_key=True, autoincrement=True)
    # index=True → standings?event_id=... / 大会順位表の絞り込みを高速化
    event_id = Column(
        Integer, ForeignKey("events.id", ondelete="CASCADE"), index=True
    )
    rank = Column(Integer)
    team = Column(String)

    event: Mapped["Event"] = relationship("Event", back_populates="standings")


class Roster(Base):
    """出場選手テーブル。大会ごとの出場メンバー（選手・コーチ）を格納。

    大会に直接ぶら下がる。md / four でカラム構成が異なるため、両者の和集合を
    1モデルに定義する（ends.is_power_play と同じ方針）。移行スクリプトは
    models.py ∩ SQLite の積集合を移すため、列が無いDBでは自動で NULL になる。
        - four DB: position / is_skip / is_vice を保持（gender は NULL）
        - md DB  : gender を保持（position / is_skip / is_vice は NULL）

    Attributes:
        id: ロスターID（主キー、自動採番）
        event_id: 所属大会ID（events.id への外部キー）
        team: チーム名（国コード略称、例: "SCO"）
        player_name: 選手・コーチ名（例: "MOUAT Bruce"）
        role: 役割（"player" / "coach"）
        position: ポジション番号（1〜5、four のみ。coach や md では NULL）
        is_skip: スキップフラグ（1=スキップ, 0=それ以外、four のみ。md では NULL）
        is_vice: バイススキップフラグ（1=バイス, 0=それ以外、four のみ。md では NULL）
        gender: 性別（"Male" / "Female"、md のみ。coach や four では NULL）
        event: 所属大会オブジェクト（relationship）
    """

    __tablename__ = "rosters"

    id = Column(Integer, primary_key=True, autoincrement=True)
    # index=True → rosters?event_id=... / 大会出場選手の絞り込みを高速化
    event_id = Column(
        Integer, ForeignKey("events.id", ondelete="CASCADE"), index=True
    )
    team = Column(String)
    player_name = Column(String)
    role = Column(String)
    # four DB のみ保持（md では NULL）
    position = Column(Integer)
    is_skip = Column(Integer)
    is_vice = Column(Integer)
    # md DB のみ保持（four では NULL）
    gender = Column(String)

    event: Mapped["Event"] = relationship("Event", back_populates="rosters")
