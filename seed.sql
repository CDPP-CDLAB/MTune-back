-- =====================================================================
--  MTune — 초기 시드 데이터 (schema.sql 적용 후 1회 실행)
--  · study_config 단일 행 (주차 날짜 = KST 기준 확정 일정)
--  · 플레이리스트 18개 (장르 6 × 주차 3) 껍데기 — 트랙은 관리자 화면에서 업로드
-- =====================================================================

SET timezone = 'Asia/Seoul';

-- ---------------------------------------------------------------------
-- 연구 전역 설정
--   1주차 2026-07-20 ~ 07-26
--   2주차 2026-07-27 ~ 08-02
--   3주차 2026-08-03 ~ 08-09
--   모집: 지금 ~ 07-19 (study_start_date 도달 시 자동 마감) 또는 정원 20명
-- ---------------------------------------------------------------------
INSERT INTO study.study_config (
    id, capacity, min_participants, recruitment_open, study_start_date,
    week1_start, week1_end, week2_start, week2_end, week3_start, week3_end,
    phq9_exclude_threshold, retention_years
) VALUES (
    1, 20, 10, TRUE, DATE '2026-07-20',
    DATE '2026-07-20', DATE '2026-07-26',
    DATE '2026-07-27', DATE '2026-08-02',
    DATE '2026-08-03', DATE '2026-08-09',
    15, 3
)
ON CONFLICT (id) DO NOTHING;


-- ---------------------------------------------------------------------
-- 플레이리스트 18개 (6장르 × 3주차) — 트랙 2~3곡은 관리자 화면에서 업로드
--   제목은 임시. 관리자 화면에서 수정 가능
-- ---------------------------------------------------------------------
INSERT INTO study.study_playlist (genre_tag, week, title, description) VALUES
    ('ballad',        1, '발라드 · 1주차',        NULL),
    ('ballad',        2, '발라드 · 2주차',        NULL),
    ('ballad',        3, '발라드 · 3주차',        NULL),
    ('indie_pop',     1, '인디팝 · 1주차',        NULL),
    ('indie_pop',     2, '인디팝 · 2주차',        NULL),
    ('indie_pop',     3, '인디팝 · 3주차',        NULL),
    ('rnb',           1, 'R&B / 소울 · 1주차',    NULL),
    ('rnb',           2, 'R&B / 소울 · 2주차',    NULL),
    ('rnb',           3, 'R&B / 소울 · 3주차',    NULL),
    ('acoustic_folk', 1, '어쿠스틱 포크 · 1주차', NULL),
    ('acoustic_folk', 2, '어쿠스틱 포크 · 2주차', NULL),
    ('acoustic_folk', 3, '어쿠스틱 포크 · 3주차', NULL),
    ('city_pop',      1, '시티팝 · 1주차',        NULL),
    ('city_pop',      2, '시티팝 · 2주차',        NULL),
    ('city_pop',      3, '시티팝 · 3주차',        NULL),
    ('alt_rock',      1, '얼터너티브 록 · 1주차', NULL),
    ('alt_rock',      2, '얼터너티브 록 · 2주차', NULL),
    ('alt_rock',      3, '얼터너티브 록 · 3주차', NULL)
ON CONFLICT (genre_tag, week) DO NOTHING;

-- 트랙이 하나도 없는 플레이리스트는 참가자에게 보이면 안 된다.
-- API(GET /api/receptive/playlists)는 트랙이 1개 이상인 것만 내려준다.
