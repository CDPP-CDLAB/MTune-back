"""관리자 API — 비밀번호 1개(.env) + 서명 쿠키.

여기서만 이름·전화번호가 응답에 나간다 (수동 문자 발송 명단). 그 외 경로는 절대 내보내지 않는다.

철회(withdraw) = **linking 행 물리 삭제** → 실험 데이터는 participant_id만 남아 완전 익명이 된다.
드랍(dropped) = 무응답 이탈. 데이터는 유지한다. CONSORT 흐름도에서 칸이 다르므로 구분한다.
"""
import csv
import hmac
import io
from datetime import datetime

from fastapi import APIRouter, Depends, File, Form, HTTPException, Response, UploadFile, status
from sqlalchemy import delete, func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.db import get_db
from app.core.deps import require_admin
from app.core.security import ADMIN_COOKIE, sign_session
from app.models.linking import Identity, SmsLog
from app.models.participant import CrisisEvent, Participant, StudySession
from app.models.receptive import Comment, Playlist, Track
from app.models.song import GENRE_TAGS, VOCALS, Song
from app.schemas.admin import (
    AdminCommentOut,
    AdminLoginIn,
    AdminPlaylistOut,
    AdminTrackOut,
    AssignmentCommitIn,
    AssignmentRowOut,
    ConfigOut,
    ConfigPatchIn,
    CrisisHandleIn,
    CrisisOut,
    OverviewOut,
    ParticipantOut,
    PlaylistIn,
    PlaylistPatchIn,
    SeedCommentIn,
    SeedSongOut,
    SmsMarkIn,
    SmsRowOut,
)
from app.services import assignment, storage
from app.services.week import get_config

router = APIRouter(prefix="/api/admin", tags=["admin"])

MAX_TRACK_SEC = 300
EXPORT_VIEWS = {
    "participant_master": "study.v_participant_master",
    "phq9_wide": "study.v_phq9_wide",
    "sam_wide": "study.v_sam_wide",
    "umux_wide": "study.v_umux_wide",
    "social_presence_wide": "study.v_social_presence_wide",
    "comment_engagement": "study.v_comment_engagement",
    "weekly_retention": "study.v_weekly_retention",
    "event_log": "study.study_event_log",
}


# ── 인증 ──────────────────────────────────────────────────────────────
@router.post("/login")
async def login(body: AdminLoginIn, response: Response) -> dict:
    # 상수 시간 비교. 바이트로 넘긴다 — compare_digest는 비ASCII 문자열을 거부한다(한글 비밀번호 → 500)
    if not hmac.compare_digest(body.password.encode(), settings.ADMIN_PASSWORD.encode()):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"code": "WRONG_PASSWORD", "message": "비밀번호가 올바르지 않습니다."},
        )
    response.set_cookie(
        ADMIN_COOKIE,
        sign_session({"admin": True}, salt="admin"),
        max_age=settings.SESSION_MAX_AGE,
        httponly=True,
        secure=settings.COOKIE_SECURE,
        samesite="lax",
        path="/",
    )
    return {"ok": True}


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
async def logout(response: Response) -> None:
    response.delete_cookie(ADMIN_COOKIE, path="/")


# ── 대시보드 ──────────────────────────────────────────────────────────
@router.get("/overview", response_model=OverviewOut, dependencies=[Depends(require_admin)])
async def overview(db: AsyncSession = Depends(get_db)) -> OverviewOut:
    cfg = await get_config(db)
    enrolled = await db.scalar(
        select(func.count()).select_from(Participant).where(Participant.is_synthetic.is_(False))
    ) or 0
    assigned = await db.scalar(
        select(func.count()).select_from(Participant).where(Participant.arm.is_not(None))
    ) or 0
    open_crisis = await db.scalar(
        select(func.count()).select_from(CrisisEvent).where(CrisisEvent.handled_at.is_(None))
    ) or 0

    rows = (
        await db.execute(
            select(
                StudySession.week,
                StudySession.arm,
                func.count().label("started"),
                func.count().filter(StudySession.is_complete).label("completed"),
                func.count().filter(StudySession.is_missed).label("missed"),
            )
            .where(StudySession.is_synthetic.is_(False))
            .group_by(StudySession.week, StudySession.arm)
            .order_by(StudySession.week, StudySession.arm)
        )
    ).all()

    return OverviewOut(
        enrolled=int(enrolled),
        capacity=cfg.capacity,
        recruitment_open=cfg.recruitment_open,
        assigned=int(assigned),
        open_crisis=int(open_crisis),
        weeks=[
            {"week": w, "arm": a, "started": s, "completed": c, "missed": m}
            for w, a, s, c, m in rows
        ],
    )


# ── 참가자 ────────────────────────────────────────────────────────────
@router.get("/participants", response_model=list[ParticipantOut], dependencies=[Depends(require_admin)])
async def participants(db: AsyncSession = Depends(get_db)) -> list[ParticipantOut]:
    people = (
        await db.scalars(select(Participant).order_by(Participant.participant_id))
    ).all()

    done_rows = (
        await db.execute(
            select(StudySession.participant_id, StudySession.week).where(StudySession.is_complete)
        )
    ).all()
    done: dict[int, list[int]] = {}
    for pid, week in done_rows:
        done.setdefault(pid, []).append(week)

    return [
        ParticipantOut(
            participant_id=p.participant_id,
            participant_code=p.participant_code,
            display_nickname=p.display_nickname,
            arm=p.arm,
            status=p.status,
            gender=p.gender,
            birth_year=p.birth_year,
            phq9_baseline_score=p.phq9_baseline_score,
            phq9_exit_score=p.phq9_exit_score,
            enrolled_at=p.enrolled_at,
            weeks_completed=sorted(done.get(p.participant_id, [])),
        )
        for p in people
    ]


@router.post("/participants/{participant_id}/withdraw", dependencies=[Depends(require_admin)])
async def withdraw(participant_id: int, db: AsyncSession = Depends(get_db)) -> dict:
    """철회 — linking 행을 **물리 삭제**한다. 실험 데이터는 익명 상태로 남아 분석에 계속 쓴다."""
    person = await _get_participant(db, participant_id)
    now = datetime.now(settings.tz)

    await db.execute(delete(Identity).where(Identity.participant_id == participant_id))
    person.status = "withdrawn"
    person.withdrawn_at = now
    person.deleted_at = now     # 완전 익명화 시점
    await db.flush()

    return {"ok": True, "message": "이름·전화번호·생년월일·PIN이 삭제되었습니다. 실험 데이터는 익명으로 유지됩니다."}


@router.post("/participants/{participant_id}/drop", dependencies=[Depends(require_admin)])
async def drop(participant_id: int, db: AsyncSession = Depends(get_db)) -> dict:
    """드랍 — 무응답 이탈(연구팀 판정). 데이터는 그대로 둔다."""
    person = await _get_participant(db, participant_id)
    person.status = "dropped"
    person.dropped_at = datetime.now(settings.tz)
    await db.flush()
    return {"ok": True}


# ── arm 배정 ──────────────────────────────────────────────────────────
@router.get("/assignment/preview", response_model=list[AssignmentRowOut], dependencies=[Depends(require_admin)])
async def assignment_preview(
    seed: int | None = None, db: AsyncSession = Depends(get_db)
) -> list[AssignmentRowOut]:
    """PHQ-9 정렬 → 2명씩 짝 → 짝 안에서 무작위. 저장하지 않는다."""
    try:
        rows = await assignment.preview(db, seed=seed)
    except assignment.AssignmentError as exc:
        raise HTTPException(status_code=409, detail={"code": "ASSIGN_ERROR", "message": str(exc)}) from exc
    return [AssignmentRowOut(**row.__dict__) for row in rows]


@router.post("/assignment/commit", dependencies=[Depends(require_admin)])
async def assignment_commit(
    body: AssignmentCommitIn, db: AsyncSession = Depends(get_db)
) -> dict:
    already = await db.scalar(select(Participant.participant_id).where(Participant.arm.is_not(None)))
    if already is not None:
        raise HTTPException(
            status_code=409,
            detail={"code": "ALREADY_ASSIGNED", "message": "이미 배정된 참가자가 있습니다. 재배정은 허용하지 않습니다."},
        )

    rows = [assignment.AssignmentRow(**r.model_dump()) for r in body.rows]
    count = await assignment.commit(db, rows)
    return {"ok": True, "assigned": count}


# ── 문자 발송 (수동) ──────────────────────────────────────────────────
@router.get("/sms", response_model=list[SmsRowOut], dependencies=[Depends(require_admin)])
async def sms_list(week: int, db: AsyncSession = Depends(get_db)) -> list[SmsRowOut]:
    """주차별 발송 명단. **이 응답에만 이름·전화번호가 들어간다.**"""
    rows = (
        await db.execute(
            select(Participant, Identity)
            .join(Identity, Identity.participant_id == Participant.participant_id)
            .where(Participant.arm.is_not(None), Participant.status == "in_progress")
            .order_by(Participant.participant_id)
        )
    ).all()

    sent_ids = set(
        (
            await db.scalars(
                select(SmsLog.participant_id).where(
                    SmsLog.week == week, SmsLog.status.in_(["sent", "manual_sent"])
                )
            )
        ).all()
    )

    return [
        SmsRowOut(
            participant_id=p.participant_id,
            participant_code=p.participant_code,
            full_name=i.full_name,
            phone=i.phone,
            sent=p.participant_id in sent_ids,
        )
        for p, i in rows
    ]


@router.post("/sms/mark", dependencies=[Depends(require_admin)])
async def sms_mark(body: SmsMarkIn, db: AsyncSession = Depends(get_db)) -> dict:
    existing = await db.scalar(
        select(SmsLog).where(
            SmsLog.participant_id == body.participant_id,
            SmsLog.week == body.week,
            SmsLog.template_code == body.template_code,
        )
    )
    now = datetime.now(settings.tz)

    if body.sent:
        if existing is None:
            db.add(
                SmsLog(
                    participant_id=body.participant_id,
                    week=body.week,
                    template_code=body.template_code,
                    status="manual_sent",
                    sent_at=now,
                )
            )
        else:
            existing.status = "manual_sent"
            existing.sent_at = now
    elif existing is not None:
        await db.delete(existing)   # 체크 해제

    await db.flush()
    return {"ok": True}


# ── 플레이리스트 · 트랙 ───────────────────────────────────────────────
@router.get("/playlists", response_model=list[AdminPlaylistOut], dependencies=[Depends(require_admin)])
async def admin_playlists(db: AsyncSession = Depends(get_db)) -> list[AdminPlaylistOut]:
    playlists = (await db.scalars(select(Playlist).order_by(Playlist.week, Playlist.id))).all()
    tracks = (await db.scalars(select(Track).order_by(Track.playlist_id, Track.track_order))).all()

    counts = dict(
        (
            await db.execute(
                select(Comment.track_id, func.count())
                .where(Comment.deleted_at.is_(None))
                .group_by(Comment.track_id)
            )
        ).all()
    )

    by_playlist: dict[int, list[AdminTrackOut]] = {}
    for t in tracks:
        by_playlist.setdefault(t.playlist_id, []).append(
            AdminTrackOut(
                track_id=t.id,
                playlist_id=t.playlist_id,
                track_order=t.track_order,
                title=t.title,
                artist=t.artist,
                audio_url=t.audio_url,
                duration_sec=t.duration_sec,
                comment_count=int(counts.get(t.id, 0)),
            )
        )

    return [
        AdminPlaylistOut(
            playlist_id=p.id,
            genre_tag=p.genre_tag,
            week=p.week,
            title=p.title,
            description=p.description,
            is_active=p.is_active,
            tracks=by_playlist.get(p.id, []),
        )
        for p in playlists
    ]


@router.post("/playlists", dependencies=[Depends(require_admin)])
async def create_playlist(body: PlaylistIn, db: AsyncSession = Depends(get_db)) -> dict:
    if body.genre_tag not in GENRE_TAGS:
        raise HTTPException(status_code=400, detail={"code": "INVALID_GENRE", "message": "장르가 올바르지 않습니다."})

    playlist = Playlist(
        genre_tag=body.genre_tag,
        week=body.week,
        title=body.title,
        description=body.description,
        is_active=True,
    )
    db.add(playlist)
    await db.flush()
    return {"playlist_id": playlist.id}


@router.patch("/playlists/{playlist_id}", dependencies=[Depends(require_admin)])
async def patch_playlist(
    playlist_id: int, body: PlaylistPatchIn, db: AsyncSession = Depends(get_db)
) -> dict:
    playlist = await db.scalar(select(Playlist).where(Playlist.id == playlist_id))
    if playlist is None:
        raise HTTPException(status_code=404, detail={"code": "NOT_FOUND", "message": "플레이리스트가 없습니다."})

    for field, value in body.model_dump(exclude_none=True).items():
        setattr(playlist, field, value)
    await db.flush()
    return {"ok": True}


@router.post("/playlists/{playlist_id}/tracks", dependencies=[Depends(require_admin)])
async def upload_track(
    playlist_id: int,
    file: UploadFile = File(...),
    title: str = Form(...),
    track_order: int = Form(...),
    artist: str | None = Form(None),
    duration_sec: int | None = Form(None),
    db: AsyncSession = Depends(get_db),
) -> dict:
    """mp3 업로드. 길이는 서버가 ffprobe로 읽는다 (실패하면 duration_sec를 직접 넘겨야 한다)."""
    playlist = await db.scalar(select(Playlist).where(Playlist.id == playlist_id))
    if playlist is None:
        raise HTTPException(status_code=404, detail={"code": "NOT_FOUND", "message": "플레이리스트가 없습니다."})
    if not (1 <= track_order <= 3):
        raise HTTPException(status_code=400, detail={"code": "INVALID_ORDER", "message": "트랙 순번은 1~3입니다."})

    content = await file.read()
    duration = duration_sec or storage.probe_duration_sec(content)
    if duration is None:
        raise HTTPException(
            status_code=400,
            detail={"code": "DURATION_UNKNOWN", "message": "음원 길이를 읽지 못했습니다. duration_sec를 직접 입력해 주세요."},
        )
    if duration > MAX_TRACK_SEC:
        raise HTTPException(
            status_code=400,
            detail={"code": "TOO_LONG", "message": f"트랙은 최대 5분({MAX_TRACK_SEC}초)입니다. (현재 {duration}초)"},
        )

    track = Track(
        playlist_id=playlist_id,
        track_order=track_order,
        title=title,
        artist=artist,
        audio_url="",           # id를 받은 뒤에 채운다
        duration_sec=duration,
    )
    db.add(track)
    await db.flush()

    track.audio_url = storage.save_track(track.id, content)
    await db.flush()

    return {"track_id": track.id, "duration_sec": duration, "audio_url": track.audio_url}


@router.delete("/tracks/{track_id}", dependencies=[Depends(require_admin)])
async def delete_track(track_id: int, db: AsyncSession = Depends(get_db)) -> dict:
    track = await db.scalar(select(Track).where(Track.id == track_id))
    if track is None:
        raise HTTPException(status_code=404, detail={"code": "NOT_FOUND", "message": "트랙이 없습니다."})

    storage.delete(track.audio_url)
    await db.delete(track)      # 댓글은 CASCADE로 함께 삭제된다
    await db.flush()
    return {"ok": True}


# ── 시드 댓글 ─────────────────────────────────────────────────────────
@router.get("/comments", response_model=list[AdminCommentOut], dependencies=[Depends(require_admin)])
async def admin_comments(
    track_id: int | None = None, week: int | None = None, db: AsyncSession = Depends(get_db)
) -> list[AdminCommentOut]:
    query = select(Comment, Participant.participant_code).outerjoin(
        Participant, Participant.participant_id == Comment.participant_id
    ).where(Comment.deleted_at.is_(None))

    if track_id is not None:
        query = query.where(Comment.track_id == track_id)
    if week is not None:
        query = query.where(Comment.week == week)

    rows = (await db.execute(query.order_by(Comment.track_id, Comment.position_sec))).all()

    return [
        AdminCommentOut(
            comment_id=c.id,
            track_id=c.track_id,
            week=c.week,
            position_sec=c.position_sec,
            nickname=c.display_nickname,
            body=c.body,
            is_seed=c.is_seed,
            participant_code=code,
        )
        for c, code in rows
    ]


@router.post("/comments", dependencies=[Depends(require_admin)])
async def create_seed_comment(body: SeedCommentIn, db: AsyncSession = Depends(get_db)) -> dict:
    comment = await _add_seed_comment(db, body)
    await db.flush()
    return {"comment_id": comment.id}


@router.post("/comments/bulk", dependencies=[Depends(require_admin)])
async def bulk_seed_comments(file: UploadFile = File(...), db: AsyncSession = Depends(get_db)) -> dict:
    """CSV 일괄 등록 — 컬럼: track_id,week,position_sec,nickname,body"""
    raw = (await file.read()).decode("utf-8-sig")
    reader = csv.DictReader(io.StringIO(raw))

    created, errors = 0, []
    for line_no, row in enumerate(reader, start=2):
        try:
            body = SeedCommentIn(
                track_id=int(row["track_id"]),
                week=int(row["week"]),
                position_sec=int(row["position_sec"]),
                nickname=row["nickname"].strip(),
                body=row["body"].strip(),
            )
            await _add_seed_comment(db, body)
            created += 1
        except Exception as exc:  # noqa: BLE001
            errors.append(f"{line_no}행: {exc}")

    await db.flush()
    return {"created": created, "errors": errors}


async def _add_seed_comment(db: AsyncSession, body: SeedCommentIn) -> Comment:
    track = await db.scalar(select(Track).where(Track.id == body.track_id))
    if track is None:
        raise HTTPException(status_code=404, detail={"code": "NOT_FOUND", "message": f"트랙 {body.track_id}이 없습니다."})
    if body.position_sec > track.duration_sec:
        raise HTTPException(
            status_code=400,
            detail={"code": "INVALID_POSITION", "message": f"트랙 길이({track.duration_sec}초)를 벗어난 시점입니다."},
        )

    comment = Comment(
        track_id=body.track_id,
        week=body.week,
        is_seed=True,
        participant_id=None,
        display_nickname=body.nickname,
        position_sec=body.position_sec,
        body=body.body,
        created_at=datetime.now(settings.tz),
    )
    db.add(comment)
    await db.flush()
    return comment


@router.delete("/comments/{comment_id}", dependencies=[Depends(require_admin)])
async def delete_comment(comment_id: int, db: AsyncSession = Depends(get_db)) -> dict:
    comment = await db.scalar(select(Comment).where(Comment.id == comment_id))
    if comment is None:
        raise HTTPException(status_code=404, detail={"code": "NOT_FOUND", "message": "댓글이 없습니다."})
    comment.deleted_at = datetime.now(settings.tz)   # soft delete
    await db.flush()
    return {"ok": True}


# ── 시드 공유곡 (Active) ──────────────────────────────────────────────
@router.get("/seed-songs", response_model=list[SeedSongOut], dependencies=[Depends(require_admin)])
async def seed_songs(db: AsyncSession = Depends(get_db)) -> list[SeedSongOut]:
    songs = (await db.scalars(select(Song).where(Song.is_seed.is_(True)).order_by(Song.id))).all()
    return [
        SeedSongOut(
            song_id=s.id,
            title_ko=s.title_ko,
            lyrics_ko=s.lyrics_ko,
            audio_url=s.audio_url,
            duration_sec=s.duration_sec,
            genre_tag=s.genre_tag,
            vocal_preference=s.vocal_preference,
            nickname=s.share_nickname,
        )
        for s in songs
    ]


@router.post("/seed-songs", dependencies=[Depends(require_admin)])
async def create_seed_song(
    file: UploadFile = File(...),
    title_ko: str = Form(...),
    lyrics_ko: str = Form(...),
    share_nickname: str = Form(...),
    genre_tag: str = Form(...),
    vocal_preference: str = Form("female"),
    db: AsyncSession = Depends(get_db),
) -> dict:
    """Active arm에 미리 심어두는 공유곡. 공유가 0개면 아무도 공유하지 않기 때문에 마중물이 필요하다."""
    if genre_tag not in GENRE_TAGS:
        raise HTTPException(status_code=400, detail={"code": "INVALID_GENRE", "message": "장르가 올바르지 않습니다."})
    if vocal_preference not in VOCALS:
        raise HTTPException(status_code=400, detail={"code": "INVALID_VOCAL", "message": "보컬 값이 올바르지 않습니다."})

    content = await file.read()
    now = datetime.now(settings.tz)

    song = Song(
        is_seed=True,
        participant_id=None,
        week=None,
        attempt_no=None,
        emotion_text=None,          # 시드곡에는 감정 텍스트가 없다 (CHECK 제약)
        vocal_preference=vocal_preference,
        genre_tag=genre_tag,
        title_ko=title_ko[:40],
        lyrics_ko=lyrics_ko,
        status="succeeded",
        is_shared=True,
        shared_at=now,
        share_nickname=share_nickname[:30],
        audio_url="pending",        # CHECK(audio_url IS NOT NULL) 때문에 임시값 → 아래에서 교체
        duration_sec=storage.probe_duration_sec(content),
        created_at=now,
    )
    db.add(song)
    await db.flush()

    song.audio_url = storage.save_song(song.id, content)
    await db.flush()

    return {"song_id": song.id, "audio_url": song.audio_url, "duration_sec": song.duration_sec}


@router.delete("/seed-songs/{song_id}", dependencies=[Depends(require_admin)])
async def delete_seed_song(song_id: int, db: AsyncSession = Depends(get_db)) -> dict:
    song = await db.scalar(select(Song).where(Song.id == song_id, Song.is_seed.is_(True)))
    if song is None:
        raise HTTPException(status_code=404, detail={"code": "NOT_FOUND", "message": "시드곡이 없습니다."})

    storage.delete(song.audio_url or "")
    await db.delete(song)
    await db.flush()
    return {"ok": True}


# ── Crisis ───────────────────────────────────────────────────────────
@router.get("/crisis", response_model=list[CrisisOut], dependencies=[Depends(require_admin)])
async def crisis_list(handled: bool = False, db: AsyncSession = Depends(get_db)) -> list[CrisisOut]:
    query = select(CrisisEvent, Participant.participant_code).join(
        Participant, Participant.participant_id == CrisisEvent.participant_id
    )
    query = query.where(
        CrisisEvent.handled_at.is_not(None) if handled else CrisisEvent.handled_at.is_(None)
    )
    rows = (await db.execute(query.order_by(CrisisEvent.detected_at.desc()))).all()

    return [
        CrisisOut(
            id=e.id,
            participant_code=code,
            week=e.week,
            source=e.source,
            detail=e.detail,
            detected_at=e.detected_at,
            handled_at=e.handled_at,
            action_note=e.action_note,
        )
        for e, code in rows
    ]


@router.post("/crisis/{crisis_id}/handle", dependencies=[Depends(require_admin)])
async def handle_crisis(
    crisis_id: int, body: CrisisHandleIn, db: AsyncSession = Depends(get_db)
) -> dict:
    event = await db.scalar(select(CrisisEvent).where(CrisisEvent.id == crisis_id))
    if event is None:
        raise HTTPException(status_code=404, detail={"code": "NOT_FOUND", "message": "위기 이벤트가 없습니다."})

    event.handled_at = datetime.now(settings.tz)
    event.handled_by = body.handled_by
    event.action_note = body.action_note
    await db.flush()
    return {"ok": True}


# ── 설정 · Export ────────────────────────────────────────────────────
@router.get("/config", response_model=ConfigOut, dependencies=[Depends(require_admin)])
async def get_study_config(db: AsyncSession = Depends(get_db)) -> ConfigOut:
    cfg = await get_config(db)
    return ConfigOut(
        capacity=cfg.capacity,
        recruitment_open=cfg.recruitment_open,
        close_reason=cfg.close_reason,
        study_start_date=cfg.study_start_date,
        week1_start=cfg.week1_start,
        week1_end=cfg.week1_end,
        week2_start=cfg.week2_start,
        week2_end=cfg.week2_end,
        week3_start=cfg.week3_start,
        week3_end=cfg.week3_end,
        phq9_exclude_threshold=cfg.phq9_exclude_threshold,
        retention_years=cfg.retention_years,
    )


@router.patch("/config", dependencies=[Depends(require_admin)])
async def patch_study_config(body: ConfigPatchIn, db: AsyncSession = Depends(get_db)) -> dict:
    cfg = await get_config(db)
    changes = body.model_dump(exclude_none=True)

    for field, value in changes.items():
        setattr(cfg, field, value)
    if "week1_start" in changes:
        cfg.study_start_date = changes["week1_start"]
    if changes.get("recruitment_open") is False:
        cfg.close_reason = "manual"
        cfg.recruitment_closed_at = datetime.now(settings.tz)

    cfg.updated_at = datetime.now(settings.tz)
    await db.flush()
    return {"ok": True}


@router.get("/export/{view}.csv", dependencies=[Depends(require_admin)])
async def export_csv(view: str, db: AsyncSession = Depends(get_db)) -> Response:
    """분석용 CSV. **이름·전화번호는 어느 뷰에도 없다** (study 스키마만 조회한다)."""
    if view not in EXPORT_VIEWS:
        raise HTTPException(
            status_code=404,
            detail={"code": "UNKNOWN_VIEW", "message": f"내보낼 수 있는 뷰: {sorted(EXPORT_VIEWS)}"},
        )

    result = await db.execute(text(f"SELECT * FROM {EXPORT_VIEWS[view]}"))  # noqa: S608 — 화이트리스트만
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(result.keys())
    writer.writerows(result.all())

    return Response(
        content=buffer.getvalue().encode("utf-8-sig"),   # 엑셀 한글 깨짐 방지
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{view}.csv"'},
    )


async def _get_participant(db: AsyncSession, participant_id: int) -> Participant:
    person = await db.scalar(select(Participant).where(Participant.participant_id == participant_id))
    if person is None:
        raise HTTPException(status_code=404, detail={"code": "NOT_FOUND", "message": "참가자가 없습니다."})
    return person
