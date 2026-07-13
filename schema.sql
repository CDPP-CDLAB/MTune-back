-- =====================================================================
--  MTune — PostgreSQL Schema (운영용, v1.1)
--  IHCI 2026 / 3주 종단 추적 연구 (N=10~20, between-subjects, arm 고정)
--
--  v1.0(mtune_schema_postgres.sql) → v1.1 변경분
--   ① study_song: 연구팀 시드 공유곡 허용 (is_seed, participant_id/emotion_text/week/attempt_no NULL 허용)
--   ② study_config: 주차 날짜 3쌍 명시 (7일 자동계산 대신 고정 날짜)
--   ③ link_sms_log: 수동 발송 기록용 status 'manual_sent' 추가
--   ④ study_participant.display_nickname 추가 (댓글·공유곡에 노출되는 익명 닉네임)
--   ⑤ 테이블 생성 순서 수정 (study → linking. v1.0은 linking이 먼저라 FK가 깨졌다)
--
--  [설계 원칙]
--   1. linking(개인정보) / study(실험데이터) 스키마 물리 분리 + 계정 권한 분리
--   2. 컬럼 암호화 없음. PIN(argon2id 해시)만 단방향
--   3. 설문은 문항 단위(long) 저장 → RQ3b item 수준 이탈 분석 가능. 분석용 wide VIEW 제공
--   4. 행동 로그는 단일 event_log(JSONB). 핵심 사실은 정식 테이블에도 기록
--   5. 대리키는 INTEGER(SERIAL). 도메인 값은 ENUM 대신 VARCHAR + CHECK
--   6. 철회 시 linking 행만 파기 → 실험 데이터는 완전 익명 상태로 존속
--
--  [시간] 모든 TIMESTAMPTZ = 절대 시각. 표시/조회/export는 Asia/Seoul로 직렬화한다.
-- =====================================================================

CREATE SCHEMA IF NOT EXISTS study;     -- 실험 데이터 전용 (분석자 접근 대상)
CREATE SCHEMA IF NOT EXISTS linking;   -- 개인정보 전용 (문자 발송 / 로그인)

-- ---------------------------------------------------------------------
-- 도메인 값 (ENUM 대신 VARCHAR + CHECK)
--   arm            : active | receptive
--   status         : pre_participation | in_progress | completed | withdrawn | dropped
--   gender         : male | female | prefer_not_to_say  (NOT NULL)
--   instrument     : PHQ9 | SAM | UMUX_LITE | SOCIAL_PRESENCE
--   phase          : screening | pre | post | exit
--   genre_tag      : ballad | indie_pop | rnb | acoustic_folk | city_pop | alt_rock
--   vocal          : female | male
--   song status    : pending | generating | succeeded | failed | blocked_crisis
--   crisis source  : phq9-9 | gemini | manual
--   llm stage      : gemini_convert | music_generate
--   sms status     : queued | sent | failed | manual_sent
-- ---------------------------------------------------------------------


-- =====================================================================
--  [study] 실험 데이터 스키마 — 실명·전화번호 없음
-- =====================================================================

-- 연구 전역 설정 (단일 행)
CREATE TABLE study.study_config (
    id                      SMALLINT     PRIMARY KEY DEFAULT 1 CHECK (id = 1),
    capacity                SMALLINT     NOT NULL DEFAULT 20,     -- pre_participation 정원
    min_participants        SMALLINT     NOT NULL DEFAULT 10,
    recruitment_open        BOOLEAN      NOT NULL DEFAULT TRUE,   -- FALSE면 스크리닝/등록 잠김
    recruitment_closed_at   TIMESTAMPTZ,
    close_reason            VARCHAR(30) CHECK (close_reason IN ('capacity_reached','start_date_reached','manual')),
    study_start_date        DATE         NOT NULL,                -- = week1_start. 도달 시 모집 자동 마감
    -- v1.1: 주차 구간을 날짜로 명시 (KST 기준). 일정이 밀리면 관리자 화면에서 수정
    week1_start             DATE         NOT NULL,
    week1_end               DATE         NOT NULL,
    week2_start             DATE         NOT NULL,
    week2_end               DATE         NOT NULL,
    week3_start             DATE         NOT NULL,
    week3_end               DATE         NOT NULL,
    phq9_exclude_threshold  SMALLINT     NOT NULL DEFAULT 15,     -- 총점 >= 15 → 제외 + 전문도움 안내
    retention_years         SMALLINT     NOT NULL DEFAULT 3,
    updated_at              TIMESTAMPTZ  NOT NULL DEFAULT now(),
    CHECK (week1_start <= week1_end AND week1_end < week2_start
       AND week2_start <= week2_end AND week2_end < week3_start
       AND week3_start <= week3_end)
);

-- 참가자 (실험 데이터의 루트). 실명·전화번호 없음
CREATE TABLE study.study_participant (
    participant_id        SERIAL       PRIMARY KEY,
    participant_code      VARCHAR(10)  NOT NULL UNIQUE,           -- 'P001' — 가명 코드
    display_nickname      VARCHAR(30)  NOT NULL UNIQUE,           -- 댓글·공유곡에 노출되는 익명 닉네임
    arm                   VARCHAR(10)  CHECK (arm IN ('active','receptive')),   -- 배정 전 NULL. 3주 고정
    status                VARCHAR(20)  NOT NULL DEFAULT 'pre_participation'
                          CHECK (status IN ('pre_participation','in_progress','completed','withdrawn','dropped')),
    gender                VARCHAR(20)  NOT NULL CHECK (gender IN ('male','female','prefer_not_to_say')),
    birth_year            SMALLINT     CHECK (birth_year BETWEEN 1940 AND 2010),
    phq9_baseline_score   SMALLINT     NOT NULL CHECK (phq9_baseline_score BETWEEN 0 AND 27),
    phq9_exit_score       SMALLINT     CHECK (phq9_exit_score BETWEEN 0 AND 27),
    is_synthetic          BOOLEAN      NOT NULL DEFAULT FALSE,    -- Browser Use 합성 사용자
    enrolled_at           TIMESTAMPTZ  NOT NULL DEFAULT now(),
    assigned_at           TIMESTAMPTZ,
    completed_at          TIMESTAMPTZ,
    withdrawn_at          TIMESTAMPTZ,
    dropped_at            TIMESTAMPTZ,
    retention_until       DATE         NOT NULL,
    deleted_at            TIMESTAMPTZ                             -- linking 행 파기 = 완전 익명화 시점
);
CREATE INDEX idx_participant_arm    ON study.study_participant (arm, status);
CREATE INDEX idx_participant_purge  ON study.study_participant (retention_until) WHERE deleted_at IS NULL;
COMMENT ON COLUMN study.study_participant.phq9_baseline_score IS '서버가 문항 응답으로 재계산한 값. 15점 이상은 애초에 참가자로 생성되지 않음';
COMMENT ON COLUMN study.study_participant.display_nickname IS '댓글·공유곡 표시용. 실명 아님. 등록 시 서버가 부여';

-- 동의 기록
CREATE TABLE study.study_consent (
    id                  SERIAL       PRIMARY KEY,
    participant_id      INTEGER      NOT NULL UNIQUE REFERENCES study.study_participant(participant_id) ON DELETE CASCADE,
    agreed_items        JSONB        NOT NULL,   -- {"personal_info":true,"sms":true,"phq9":true,"3weeks":true,"retention":true}
    agreed_at           TIMESTAMPTZ  NOT NULL DEFAULT now()
);

-- 주차 세션 (참가자 × 주차 = 1행). 완료 = /done 도달
CREATE TABLE study.study_session (
    id                  SERIAL       PRIMARY KEY,
    participant_id      INTEGER      NOT NULL REFERENCES study.study_participant(participant_id) ON DELETE CASCADE,
    week                SMALLINT     NOT NULL CHECK (week BETWEEN 1 AND 3),
    arm                 VARCHAR(10)  NOT NULL CHECK (arm IN ('active','receptive')),
    started_at          TIMESTAMPTZ  NOT NULL DEFAULT now(),
    last_seen_at        TIMESTAMPTZ,
    completed_at        TIMESTAMPTZ,                              -- /done 도달 시각. NULL = 미완료 = 이탈
    is_complete         BOOLEAN      NOT NULL DEFAULT FALSE,
    is_missed           BOOLEAN      NOT NULL DEFAULT FALSE,      -- 그 주 미접속 → 결번. 이월 없음
    exit_page           VARCHAR(60),                              -- 미완료 시 마지막 page_exit의 page_path
    device_type         VARCHAR(20),
    user_agent          TEXT,
    is_synthetic        BOOLEAN      NOT NULL DEFAULT FALSE,
    UNIQUE (participant_id, week)
);
CREATE INDEX idx_session_week ON study.study_session (week, arm, is_complete);


-- ---------------------------------------------------------------------
--  설문 (PHQ-9 / SAM / UMUX-LITE / Social Presence) — 문항 단위 저장
--    week 0 : PHQ-9 (screening)
--    week 1 : SAM(pre), SAM(post)
--    week 2 : SAM(pre), SAM(post)
--    week 3 : SAM(pre), SAM(post) + UMUX-LITE + Social Presence(Receptive) + PHQ-9(exit)
-- ---------------------------------------------------------------------
CREATE TABLE study.study_survey_response (
    id                  SERIAL       PRIMARY KEY,
    participant_id      INTEGER      NOT NULL REFERENCES study.study_participant(participant_id) ON DELETE CASCADE,
    session_id          INTEGER      REFERENCES study.study_session(id) ON DELETE SET NULL,   -- week 0은 NULL
    week                SMALLINT     NOT NULL CHECK (week BETWEEN 0 AND 3),
    instrument          VARCHAR(20)  NOT NULL CHECK (instrument IN ('PHQ9','SAM','UMUX_LITE','SOCIAL_PRESENCE')),
    phase               VARCHAR(12)  NOT NULL CHECK (phase IN ('screening','pre','post','exit')),
    started_at          TIMESTAMPTZ  NOT NULL DEFAULT now(),
    submitted_at        TIMESTAMPTZ,                              -- NULL = 도중 이탈 (item 수준 이탈의 핵심)
    is_complete         BOOLEAN      NOT NULL DEFAULT FALSE,
    -- 총점은 저장하지 않는다. 로직이 쓰는 PHQ-9 총점만 study_participant에 캐시.
    UNIQUE (participant_id, week, instrument, phase)
);
CREATE INDEX idx_survey_lookup ON study.study_survey_response (participant_id, instrument, week);

CREATE TABLE study.study_survey_item (
    response_id         INTEGER      NOT NULL REFERENCES study.study_survey_response(id) ON DELETE CASCADE,
    item_code           VARCHAR(30)  NOT NULL,   -- phq9_q1..q9 | sam_valence,sam_arousal | umux_q1,q2 | sp_q1..q4
    value               SMALLINT     NOT NULL,   -- PHQ9 0~3 / SAM 1~9 / UMUX·SP 1~7
    first_focus_at      TIMESTAMPTZ,             -- 문항 진입 시각 (문항별 소요시간)
    answered_at         TIMESTAMPTZ  NOT NULL DEFAULT now(),
    change_count        SMALLINT     NOT NULL DEFAULT 0,   -- 응답 변경 횟수 (망설임 지표)
    PRIMARY KEY (response_id, item_code)
);


-- ---------------------------------------------------------------------
--  Active arm — AI 작곡
--   · 참가자 곡: 주차당 최대 3곡(attempt_no 1–3). 전 주차 곡도 계속 청취 가능
--   · 시드 공유곡(v1.1): 연구팀이 미리 심는 곡. participant/emotion_text/week/attempt_no 없음
-- ---------------------------------------------------------------------
CREATE TABLE study.study_song (
    id                  SERIAL       PRIMARY KEY,
    is_seed             BOOLEAN      NOT NULL DEFAULT FALSE,      -- v1.1: TRUE = 연구팀 시드 공유곡
    participant_id      INTEGER      REFERENCES study.study_participant(participant_id) ON DELETE CASCADE,  -- 시드면 NULL
    session_id          INTEGER      REFERENCES study.study_session(id) ON DELETE SET NULL,
    week                SMALLINT     CHECK (week BETWEEN 1 AND 3),                -- 시드면 NULL
    attempt_no          SMALLINT     CHECK (attempt_no BETWEEN 1 AND 3),          -- 시드면 NULL

    -- 참가자 입력
    emotion_text        TEXT,                                     -- 시드면 NULL. 평문. 절대 타인 노출 금지
    vocal_preference    VARCHAR(10)  NOT NULL DEFAULT 'female' CHECK (vocal_preference IN ('female','male')),
    genre_tag           VARCHAR(20)  NOT NULL
                        CHECK (genre_tag IN ('ballad','indie_pop','rnb','acoustic_folk','city_pop','alt_rock')),

    -- Gemini 변환 결과 (모델명은 앱에 하드코딩)
    title_ko            VARCHAR(40),
    lyrics_ko           TEXT,
    style_en            TEXT,
    crisis_flag         BOOLEAN      NOT NULL DEFAULT FALSE,      -- TRUE → 생성 차단 + crisis_event

    -- 음악 생성 결과 (Mureka V8 고정)
    audio_url           TEXT,
    duration_sec        SMALLINT,

    status              VARCHAR(20)  NOT NULL DEFAULT 'pending'
                        CHECK (status IN ('pending','generating','succeeded','failed','blocked_crisis')),
    error_message       TEXT,
    gen_started_at      TIMESTAMPTZ,
    gen_completed_at    TIMESTAMPTZ,

    -- 공유 (곡 단위 opt-in, 취소 가능)
    is_shared           BOOLEAN      NOT NULL DEFAULT FALSE,
    shared_at           TIMESTAMPTZ,
    unshared_at         TIMESTAMPTZ,
    share_nickname      VARCHAR(30),                              -- 공유 시 표시 닉네임 (실명 아님)

    created_at          TIMESTAMPTZ  NOT NULL DEFAULT now(),
    UNIQUE (participant_id, week, attempt_no),                    -- 시드는 전부 NULL → UNIQUE 충돌 없음

    -- v1.1: 시드곡 / 참가자곡의 형태를 구조가 보장
    CONSTRAINT chk_song_seed CHECK (
        (is_seed = TRUE
            AND participant_id IS NULL AND emotion_text IS NULL
            AND week IS NULL AND attempt_no IS NULL
            AND is_shared = TRUE AND status = 'succeeded'
            AND share_nickname IS NOT NULL AND audio_url IS NOT NULL)
     OR (is_seed = FALSE
            AND participant_id IS NOT NULL AND emotion_text IS NOT NULL
            AND week IS NOT NULL AND attempt_no IS NOT NULL)
    )
);
CREATE INDEX idx_song_shared      ON study.study_song (is_shared, status) WHERE is_shared = TRUE;
CREATE INDEX idx_song_participant ON study.study_song (participant_id, week);
COMMENT ON COLUMN study.study_song.emotion_text IS '타인 공유 시 절대 노출 금지. 노출 대상은 audio_url / title_ko / lyrics_ko / share_nickname 뿐';
COMMENT ON COLUMN study.study_song.is_seed IS '연구팀이 미리 심는 공유곡. 분석 시 is_seed = FALSE로 제외';

-- LLM / 음악 API 원본 호출 로그 (프롬프트 인젝션 감사 · 에러 재현)
CREATE TABLE study.study_llm_call (
    id                  SERIAL       PRIMARY KEY,
    song_id             INTEGER      NOT NULL REFERENCES study.study_song(id) ON DELETE CASCADE,
    stage               VARCHAR(20)  NOT NULL CHECK (stage IN ('gemini_convert','music_generate')),
    provider            VARCHAR(30)  NOT NULL,
    model               VARCHAR(40)  NOT NULL,
    attempt             SMALLINT     NOT NULL DEFAULT 1,
    request_payload     JSONB        NOT NULL,
    response_raw        TEXT,
    is_success          BOOLEAN      NOT NULL DEFAULT FALSE,
    error_message       TEXT,
    latency_ms          INTEGER,
    called_at           TIMESTAMPTZ  NOT NULL DEFAULT now()
);
CREATE INDEX idx_llm_call_song ON study.study_llm_call (song_id, stage, attempt);


-- ---------------------------------------------------------------------
--  Receptive arm — 플레이리스트 + 타임스탬프 댓글 (비동기 co-listening)
-- ---------------------------------------------------------------------
CREATE TABLE study.study_playlist (
    id                  SERIAL       PRIMARY KEY,
    genre_tag           VARCHAR(20)  NOT NULL
                        CHECK (genre_tag IN ('ballad','indie_pop','rnb','acoustic_folk','city_pop','alt_rock')),
    week                SMALLINT     NOT NULL CHECK (week BETWEEN 1 AND 3),   -- 주차별로 다른 트랙 + 다른 시드 댓글
    title               VARCHAR(80)  NOT NULL,
    description         TEXT,
    is_active           BOOLEAN      NOT NULL DEFAULT TRUE,
    UNIQUE (genre_tag, week)
);

CREATE TABLE study.study_track (
    id                  SERIAL       PRIMARY KEY,
    playlist_id         INTEGER      NOT NULL REFERENCES study.study_playlist(id) ON DELETE CASCADE,
    track_order         SMALLINT     NOT NULL CHECK (track_order BETWEEN 1 AND 3),   -- 플레이리스트당 2~3곡
    title               VARCHAR(80)  NOT NULL,
    artist              VARCHAR(60),
    audio_url           TEXT         NOT NULL,
    duration_sec        SMALLINT     NOT NULL CHECK (duration_sec <= 300),           -- 최대 5분
    UNIQUE (playlist_id, track_order)
);

-- 참가자의 주차별 플레이리스트 선택 (매주 새로 선택)
CREATE TABLE study.study_playlist_selection (
    id                  SERIAL       PRIMARY KEY,
    participant_id      INTEGER      NOT NULL REFERENCES study.study_participant(participant_id) ON DELETE CASCADE,
    session_id          INTEGER      REFERENCES study.study_session(id) ON DELETE SET NULL,
    week                SMALLINT     NOT NULL CHECK (week BETWEEN 1 AND 3),
    playlist_id         INTEGER      NOT NULL REFERENCES study.study_playlist(id),
    selected_at         TIMESTAMPTZ  NOT NULL DEFAULT now(),
    UNIQUE (participant_id, week)
);

-- 타임스탬프 댓글 (시드 + 참가자). 같은 주차 댓글만 서로 보임
CREATE TABLE study.study_comment (
    id                  SERIAL       PRIMARY KEY,
    track_id            INTEGER      NOT NULL REFERENCES study.study_track(id) ON DELETE CASCADE,
    week                SMALLINT     NOT NULL CHECK (week BETWEEN 1 AND 3),   -- 노출 필터: 같은 주차만
    is_seed             BOOLEAN      NOT NULL DEFAULT FALSE,
    participant_id      INTEGER      REFERENCES study.study_participant(participant_id) ON DELETE SET NULL,
    session_id          INTEGER      REFERENCES study.study_session(id) ON DELETE SET NULL,
    display_nickname    VARCHAR(30)  NOT NULL,
    position_sec        SMALLINT     NOT NULL CHECK (position_sec >= 0),      -- 트랙 재생 시점(초)
    body                TEXT         NOT NULL,
    created_at          TIMESTAMPTZ  NOT NULL DEFAULT now(),
    deleted_at          TIMESTAMPTZ,
    CHECK ( (is_seed = TRUE AND participant_id IS NULL) OR (is_seed = FALSE AND participant_id IS NOT NULL) )
);
CREATE INDEX idx_comment_playback ON study.study_comment (track_id, week, position_sec) WHERE deleted_at IS NULL;
CREATE INDEX idx_comment_author   ON study.study_comment (participant_id, week);
COMMENT ON TABLE study.study_comment IS 'RQ2c: participant_id별 작성 개수(0/1/다수)를 여기서 집계';

-- 청취 로그 (Receptive 트랙 / Active 곡 통합)
--   한 행 = 재생 시작 ~ 정지/이탈 1회. 일시정지 후 이어듣기는 같은 행에 누적
CREATE TABLE study.study_listen (
    id                  SERIAL       PRIMARY KEY,
    participant_id      INTEGER      NOT NULL REFERENCES study.study_participant(participant_id) ON DELETE CASCADE,
    session_id          INTEGER      REFERENCES study.study_session(id) ON DELETE SET NULL,
    week                SMALLINT     NOT NULL CHECK (week BETWEEN 1 AND 3),
    track_id            INTEGER      REFERENCES study.study_track(id) ON DELETE CASCADE,   -- Receptive
    song_id             INTEGER      REFERENCES study.study_song(id)  ON DELETE CASCADE,   -- Active (내 곡 / 타인 공유곡 / 시드곡)
    -- 내 곡 여부 := song.participant_id = listen.participant_id
    -- 아카이브 재청취 := 위 조건 AND song.week < listen.week
    started_at          TIMESTAMPTZ  NOT NULL DEFAULT now(),
    ended_at            TIMESTAMPTZ,                              -- 벽시계 (일시정지 포함)
    listened_sec        SMALLINT,                                 -- 실제 오디오 재생 초 (일시정지 제외)
    is_completed        BOOLEAN      NOT NULL DEFAULT FALSE,
    CHECK ( (track_id IS NOT NULL AND song_id IS NULL) OR (track_id IS NULL AND song_id IS NOT NULL) )
);
CREATE INDEX idx_listen_participant ON study.study_listen (participant_id, week);


-- ---------------------------------------------------------------------
--  안전장치 — 위기 이벤트
--   ① phq9-9 : PHQ-9 9번 문항 >= 1 (총점 통과 여부와 무관. week 0 또는 3). 참가자 화면은 그대로
--   ② gemini : 감정 텍스트 crisis_flag → 곡 생성 차단 + 도움 안내
--   ③ manual : 연구팀 수동 등록
-- ---------------------------------------------------------------------
CREATE TABLE study.study_crisis_event (
    id                     SERIAL       PRIMARY KEY,
    participant_id         INTEGER      NOT NULL REFERENCES study.study_participant(participant_id) ON DELETE CASCADE,
    week                   SMALLINT     CHECK (week BETWEEN 0 AND 3),
    source                 VARCHAR(10)  NOT NULL CHECK (source IN ('phq9-9','gemini','manual')),
    song_id                INTEGER      REFERENCES study.study_song(id) ON DELETE SET NULL,
    detail                 TEXT,                                  -- 탐지 근거
    detected_at            TIMESTAMPTZ  NOT NULL DEFAULT now(),
    researcher_notified_at TIMESTAMPTZ,
    handled_at             TIMESTAMPTZ,
    handled_by             VARCHAR(40),
    action_note            TEXT
);
CREATE INDEX idx_crisis_open ON study.study_crisis_event (handled_at) WHERE handled_at IS NULL;


-- ---------------------------------------------------------------------
--  행동 로그 — 단일 이벤트 테이블 (RQ3 퍼널 / 히트맵)
-- ---------------------------------------------------------------------
CREATE TABLE study.study_event_log (
    id                  SERIAL       PRIMARY KEY,
    participant_id      INTEGER      REFERENCES study.study_participant(participant_id) ON DELETE CASCADE,  -- 등록 전 NULL
    session_id          INTEGER      REFERENCES study.study_session(id) ON DELETE SET NULL,
    anon_session_key    VARCHAR(40),                              -- 등록 전 익명 브라우저 세션 (스크리닝 퍼널)
    week                SMALLINT     CHECK (week BETWEEN 0 AND 3),
    arm                 VARCHAR(10)  CHECK (arm IN ('active','receptive')),
    event_name          VARCHAR(50)  NOT NULL,                    -- 이벤트 26종 (MTune_이벤트로깅_명세.md §3)
    page_path           VARCHAR(60),                              -- stage 수준 퍼널
    target_testid       VARCHAR(60),                              -- item 수준 퍼널 + Browser Use 앵커
    payload             JSONB        NOT NULL DEFAULT '{}',       -- 서버가 화이트리스트로 필터링해 저장
    viewport_w          SMALLINT,
    viewport_h          SMALLINT,
    pos_x               SMALLINT,                                 -- on-screen 수준
    pos_y               SMALLINT,
    scroll_depth_pct    SMALLINT,
    is_synthetic        BOOLEAN      NOT NULL DEFAULT FALSE,
    client_ts           TIMESTAMPTZ,                              -- 브라우저 시각 → 상대 간격 계산용
    server_ts           TIMESTAMPTZ  NOT NULL DEFAULT now()       -- 서버 수신 시각 → 정렬 기준
);
CREATE INDEX idx_event_funnel  ON study.study_event_log (event_name, week, arm, server_ts);
CREATE INDEX idx_event_session ON study.study_event_log (session_id, server_ts);
CREATE INDEX idx_event_anon    ON study.study_event_log (anon_session_key, server_ts);
CREATE INDEX idx_event_payload ON study.study_event_log USING GIN (payload);
COMMENT ON COLUMN study.study_event_log.payload IS '이름·전화·생년월일·PIN·감정 텍스트 원문·댓글 본문 금지. 서버가 허용 키만 남긴다';


-- =====================================================================
--  [linking] 개인정보 스키마 — 분석자 접근 금지
-- =====================================================================

-- 참가자 신원 + 로그인 자격증명
--  로그인 = 이름 + 전화번호 + 생년월일 + PIN(4자리). 5회 실패 시 10분 잠금
--  로그인 성공/실패/잠금 이벤트는 study.study_event_log에 기록 (별도 테이블 없음)
CREATE TABLE linking.link_participant_identity (
    participant_id      INTEGER      PRIMARY KEY REFERENCES study.study_participant(participant_id) ON DELETE CASCADE,
    full_name           VARCHAR(30)  NOT NULL,
    phone               VARCHAR(20)  NOT NULL UNIQUE,             -- 정규화 저장('01012345678'). 로그인 조회 키 + 중복가입 방지
    date_of_birth       DATE         NOT NULL,
    pin_hash            TEXT         NOT NULL,                    -- argon2id(4자리 PIN). 복호화 불가
    failed_login_count  SMALLINT     NOT NULL DEFAULT 0,
    locked_until        TIMESTAMPTZ,                              -- 5회 실패 → now()+10min
    created_at          TIMESTAMPTZ  NOT NULL DEFAULT now()
);
COMMENT ON TABLE  linking.link_participant_identity IS '개인정보. 철회/보관만료 시 이 행을 물리 삭제하면 실험 데이터는 완전 익명이 된다. 파기 사실은 study_participant.deleted_at에 기록';
COMMENT ON COLUMN linking.link_participant_identity.phone IS '평문 저장. 보호는 스키마 권한 분리 + 디스크 암호화로 수행';

-- 주차별 참여 링크 문자 발송 이력 (v1.1: 연구팀 수동 발송 → manual_sent)
CREATE TABLE linking.link_sms_log (
    id                  SERIAL       PRIMARY KEY,
    participant_id      INTEGER      NOT NULL REFERENCES linking.link_participant_identity(participant_id) ON DELETE CASCADE,
    week                SMALLINT     NOT NULL CHECK (week BETWEEN 1 AND 3),
    template_code       VARCHAR(40)  NOT NULL,                    -- 'week_invite' | 'week_reminder' | 'final_thanks'
    status              VARCHAR(15)  NOT NULL DEFAULT 'queued'
                        CHECK (status IN ('queued','sent','failed','manual_sent')),
    provider_msg_id     VARCHAR(80),
    error_message       TEXT,
    sent_at             TIMESTAMPTZ,
    UNIQUE (participant_id, week, template_code)
);
CREATE INDEX idx_sms_participant ON linking.link_sms_log (participant_id, week);


-- =====================================================================
--  분석용 WIDE VIEW (저장은 long, 분석은 wide)
-- =====================================================================
CREATE VIEW study.v_phq9_wide AS
SELECT r.participant_id, r.phase, r.week, SUM(i.value) AS total_score, r.submitted_at,
       MAX(i.value) FILTER (WHERE i.item_code='phq9_q1') AS q1,
       MAX(i.value) FILTER (WHERE i.item_code='phq9_q2') AS q2,
       MAX(i.value) FILTER (WHERE i.item_code='phq9_q3') AS q3,
       MAX(i.value) FILTER (WHERE i.item_code='phq9_q4') AS q4,
       MAX(i.value) FILTER (WHERE i.item_code='phq9_q5') AS q5,
       MAX(i.value) FILTER (WHERE i.item_code='phq9_q6') AS q6,
       MAX(i.value) FILTER (WHERE i.item_code='phq9_q7') AS q7,
       MAX(i.value) FILTER (WHERE i.item_code='phq9_q8') AS q8,
       MAX(i.value) FILTER (WHERE i.item_code='phq9_q9') AS q9
FROM study.study_survey_response r
JOIN study.study_survey_item i ON i.response_id = r.id
WHERE r.instrument = 'PHQ9'
GROUP BY r.id;

CREATE VIEW study.v_sam_wide AS
SELECT p.participant_id, p.arm, r.week, r.phase,
       MAX(i.value) FILTER (WHERE i.item_code='sam_valence') AS valence,
       MAX(i.value) FILTER (WHERE i.item_code='sam_arousal') AS arousal,
       r.submitted_at
FROM study.study_survey_response r
JOIN study.study_survey_item i ON i.response_id = r.id
JOIN study.study_participant p ON p.participant_id = r.participant_id
WHERE r.instrument = 'SAM'
GROUP BY p.participant_id, p.arm, r.id;

CREATE VIEW study.v_umux_wide AS
SELECT p.participant_id, p.arm, r.week, r.submitted_at,
       MAX(i.value) FILTER (WHERE i.item_code='umux_q1') AS umux_q1,
       MAX(i.value) FILTER (WHERE i.item_code='umux_q2') AS umux_q2,
       -- UMUX-LITE → SUS 환산 (Lewis 2013 회귀식)
       ROUND( 0.65 * ( ( (MAX(i.value) FILTER (WHERE i.item_code='umux_q1') - 1)
                       + (MAX(i.value) FILTER (WHERE i.item_code='umux_q2') - 1) ) / 12.0 * 100 )
              + 22.9 , 1) AS sus_equivalent
FROM study.study_survey_response r
JOIN study.study_survey_item i ON i.response_id = r.id
JOIN study.study_participant p ON p.participant_id = r.participant_id
WHERE r.instrument = 'UMUX_LITE'
GROUP BY p.participant_id, p.arm, r.id;

CREATE VIEW study.v_social_presence_wide AS
SELECT r.participant_id, r.week, r.submitted_at,
       MAX(i.value) FILTER (WHERE i.item_code='sp_q1') AS sp_q1,
       MAX(i.value) FILTER (WHERE i.item_code='sp_q2') AS sp_q2,
       MAX(i.value) FILTER (WHERE i.item_code='sp_q3') AS sp_q3,
       MAX(i.value) FILTER (WHERE i.item_code='sp_q4') AS sp_q4,
       ROUND(AVG(i.value)::numeric, 2) AS sp_mean          -- 7점 중간점 4와 비교 (RQ2a)
FROM study.study_survey_response r
JOIN study.study_survey_item i ON i.response_id = r.id
WHERE r.instrument = 'SOCIAL_PRESENCE'
GROUP BY r.id;

-- 분석 마스터: 참가자 1행 = SAM 3주 궤적 + PHQ-9 pre/exit + SUS + SP
CREATE VIEW study.v_participant_master AS
SELECT p.participant_id, p.participant_code, p.arm, p.gender, p.birth_year, p.status,
       p.phq9_baseline_score, p.phq9_exit_score,
       (p.phq9_exit_score - p.phq9_baseline_score)               AS phq9_delta,
       MAX(s.valence) FILTER (WHERE s.week=1 AND s.phase='pre')  AS w1_valence_pre,
       MAX(s.valence) FILTER (WHERE s.week=1 AND s.phase='post') AS w1_valence_post,
       MAX(s.valence) FILTER (WHERE s.week=2 AND s.phase='pre')  AS w2_valence_pre,
       MAX(s.valence) FILTER (WHERE s.week=2 AND s.phase='post') AS w2_valence_post,
       MAX(s.valence) FILTER (WHERE s.week=3 AND s.phase='pre')  AS w3_valence_pre,
       MAX(s.valence) FILTER (WHERE s.week=3 AND s.phase='post') AS w3_valence_post,
       MAX(s.arousal) FILTER (WHERE s.week=1 AND s.phase='pre')  AS w1_arousal_pre,
       MAX(s.arousal) FILTER (WHERE s.week=1 AND s.phase='post') AS w1_arousal_post,
       MAX(s.arousal) FILTER (WHERE s.week=2 AND s.phase='pre')  AS w2_arousal_pre,
       MAX(s.arousal) FILTER (WHERE s.week=2 AND s.phase='post') AS w2_arousal_post,
       MAX(s.arousal) FILTER (WHERE s.week=3 AND s.phase='pre')  AS w3_arousal_pre,
       MAX(s.arousal) FILTER (WHERE s.week=3 AND s.phase='post') AS w3_arousal_post,
       MAX(u.sus_equivalent) AS sus_equivalent,
       MAX(sp.sp_mean)       AS sp_mean
FROM study.study_participant p
LEFT JOIN study.v_sam_wide             s  ON s.participant_id  = p.participant_id
LEFT JOIN study.v_umux_wide            u  ON u.participant_id  = p.participant_id
LEFT JOIN study.v_social_presence_wide sp ON sp.participant_id = p.participant_id
WHERE p.is_synthetic = FALSE
GROUP BY p.participant_id;

-- RQ2c: 참가자별 주차별 댓글 작성 개수 (0 / 1 / 다수)
CREATE VIEW study.v_comment_engagement AS
SELECT p.participant_id, p.participant_code, s.week,
       COUNT(c.id) AS comment_count,
       CASE WHEN COUNT(c.id) = 0 THEN 'none'
            WHEN COUNT(c.id) = 1 THEN 'single'
            ELSE 'multiple' END AS engagement_level
FROM study.study_participant p
JOIN study.study_session s ON s.participant_id = p.participant_id
LEFT JOIN study.study_comment c
       ON c.participant_id = p.participant_id AND c.week = s.week
      AND c.is_seed = FALSE AND c.deleted_at IS NULL
WHERE p.arm = 'receptive'
GROUP BY p.participant_id, p.participant_code, s.week;

-- RQ3b: 주차별 잔존율 (종단 이탈)
CREATE VIEW study.v_weekly_retention AS
SELECT s.week, s.arm,
       COUNT(*)                              AS started,
       COUNT(*) FILTER (WHERE s.is_complete) AS completed,
       COUNT(*) FILTER (WHERE s.is_missed)   AS missed,
       ROUND(100.0 * COUNT(*) FILTER (WHERE s.is_complete) / NULLIF(COUNT(*),0), 1) AS completion_pct
FROM study.study_session s
WHERE s.is_synthetic = FALSE
GROUP BY s.week, s.arm
ORDER BY s.week, s.arm;


-- =====================================================================
--  권한 분리 (핵심 보호 조치)
-- =====================================================================
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'mtune_analyst') THEN
        CREATE ROLE mtune_analyst NOLOGIN;   -- 분석자: study만
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'mtune_app') THEN
        CREATE ROLE mtune_app NOLOGIN;       -- 애플리케이션: 전체
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'mtune_sms') THEN
        CREATE ROLE mtune_sms NOLOGIN;       -- 문자 발송 담당: linking 읽기 + sms_log 기록
    END IF;
END $$;

-- 분석자: study 읽기만. linking은 존재 자체를 볼 수 없음
GRANT USAGE  ON SCHEMA study TO mtune_analyst;
GRANT SELECT ON ALL TABLES IN SCHEMA study TO mtune_analyst;
ALTER DEFAULT PRIVILEGES IN SCHEMA study GRANT SELECT ON TABLES TO mtune_analyst;
REVOKE ALL ON SCHEMA linking FROM mtune_analyst;

-- 애플리케이션: 전체 읽기/쓰기 + 시퀀스
GRANT USAGE ON SCHEMA study, linking TO mtune_app;
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA study, linking TO mtune_app;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA study, linking TO mtune_app;
ALTER DEFAULT PRIVILEGES IN SCHEMA study, linking GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO mtune_app;
ALTER DEFAULT PRIVILEGES IN SCHEMA study, linking GRANT USAGE, SELECT ON SEQUENCES TO mtune_app;

-- 문자 발송: linking 읽기 + 발송 기록
GRANT USAGE  ON SCHEMA linking TO mtune_sms;
GRANT SELECT ON linking.link_participant_identity, linking.link_sms_log TO mtune_sms;
GRANT INSERT, UPDATE ON linking.link_sms_log TO mtune_sms;
GRANT USAGE, SELECT ON SEQUENCE linking.link_sms_log_id_seq TO mtune_sms;
