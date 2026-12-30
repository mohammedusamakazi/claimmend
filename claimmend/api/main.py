"""HTTP API for the review app: queues, case detail, approvals, settings, HIS intake and audit.

Every change goes through the same proposal, policy and approval path as the background worker;
the API adds no shortcut. Skipped-payer cases are listed by identifier only.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session
from starlette.middleware.sessions import SessionMiddleware

from claimmend import approvals, audit, reports, runtime, triage
from claimmend.api.deps import (
    authenticate,
    current_user,
    get_db,
    get_services,
    passwords,
    require,
    throttle,
)
from claimmend.config import get_settings
from claimmend.db import session_scope
from claimmend.domain.actions import TIERS, Tier
from claimmend.domain.cases import WORK_STATES, CaseEvent, CaseState
from claimmend.executor import apply_event
from claimmend.fhir.parse import BundleError, parse_claim
from claimmend.intake import IntakeError, check_case, poll_his
from claimmend.models import AuditEntry, ClaimCase, Draft, LearnedRule, Message, Proposal, User
from claimmend.services import Services

settings = get_settings()
owner_only = require("owner")
billing = require("billing")
WEB_DIST = Path(__file__).resolve().parents[2] / "web" / "dist"


def bootstrap_owner() -> None:
    """Create the owner account on first start from CLAIMMEND_OWNER_PASSWORD."""
    password = settings.owner_password.get_secret_value()
    if not password:
        return
    with session_scope() as session:
        if session.execute(select(User.id).limit(1)).first():
            return
        session.add(
            User(username=settings.owner_username, role="owner", password_hash=passwords.hash(password))
        )
        audit.record(
            session,
            actor="system",
            event="owner_created",
            entity="user",
            entity_id=settings.owner_username,
            data={},
        )


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    bootstrap_owner()
    yield


app = FastAPI(title="ClaimMend", version="0.1.0", lifespan=lifespan)
app.add_middleware(
    SessionMiddleware,
    secret_key=settings.session_secret.get_secret_value(),
    same_site="strict",
    https_only=settings.cookie_secure,
    max_age=12 * 3600,
)


@app.get("/health")
def health() -> dict[str, str]:
    """Liveness: the process answers."""
    return {"status": "ok"}


@app.get("/ready")
def ready(session: Session = Depends(get_db)) -> dict[str, str]:
    """Readiness: the database answers too."""
    session.execute(select(1))
    return {"status": "ready"}


# ---------------------------------------------------------------- auth and users


class Login(BaseModel):
    username: str
    password: str


@app.post("/api/auth/login", response_model=None)
def login(body: Login, request: Request, session: Session = Depends(get_db)) -> dict[str, str] | JSONResponse:
    now = datetime.now(UTC)
    if throttle.blocked(body.username, now):
        return JSONResponse({"detail": "too many failed sign-ins; try again in 15 minutes"}, status_code=429)
    user = authenticate(session, body.username, body.password)
    if user is None:
        throttle.failed(body.username, now)
        known = session.execute(select(User.id).where(User.username == body.username)).first()
        # Returned, not raised, so the session commits and the failure stays in the audit log. A
        # name that is no user is not stored: people type passwords into the username field.
        audit.record(
            session,
            actor="unknown",
            event="login_failed",
            entity="user",
            entity_id=body.username if known else "(unknown user)",
            data={},
        )
        return JSONResponse({"detail": "wrong username or password"}, status_code=401)
    throttle.succeeded(body.username)
    request.session["user_id"] = user.id
    request.session["issued"] = now.timestamp()
    return {"username": user.username, "role": user.role}


@app.post("/api/auth/logout")
def logout(request: Request) -> dict[str, bool]:
    request.session.clear()
    return {"ok": True}


@app.get("/api/auth/me")
def me(user: User = Depends(current_user)) -> dict[str, Any]:
    return {"username": user.username, "role": user.role, "demo": settings.demo_mode}


class NewUser(BaseModel):
    username: str
    password: str
    role: str = "billing"


@app.get("/api/users")
def list_users(_: User = Depends(owner_only), session: Session = Depends(get_db)) -> list[dict[str, Any]]:
    return [
        {"username": u.username, "role": u.role, "disabled": u.disabled, "created": u.created_at.isoformat()}
        for u in session.execute(select(User).order_by(User.username)).scalars()
    ]


class NewPassword(BaseModel):
    password: str
    current_password: str = ""  # needed when you change your own


@app.post("/api/users/{username}/password")
def set_password(
    username: str,
    body: NewPassword,
    request: Request,
    me: User = Depends(current_user),
    session: Session = Depends(get_db),
) -> dict[str, bool]:
    """The owner sets anyone's password; anyone changes their own with the current one."""
    user = session.execute(select(User).where(User.username == username)).scalar_one_or_none()
    if user is None:
        raise HTTPException(404, "no such user")
    if user.id == me.id:
        if not passwords.verify(body.current_password, me.password_hash):
            raise HTTPException(403, "current password is wrong")
    elif me.role != "owner":
        raise HTTPException(403, "only the owner sets another user's password")
    if len(body.password) < 12:
        raise HTTPException(400, "password at least 12 characters")
    now = datetime.now(UTC)
    user.password_hash = passwords.hash(body.password)
    user.sessions_valid_after = now  # every open session of this user ends
    audit.record(
        session, actor=f"user:{me.username}", event="password_set", entity="user", entity_id=username, data={}
    )
    if user.id == me.id:
        request.session["issued"] = now.timestamp()  # keep the session that made the change
    return {"ok": True}


class Disable(BaseModel):
    disabled: bool


@app.post("/api/users/{username}/disable")
def disable_user(
    username: str, body: Disable, owner: User = Depends(owner_only), session: Session = Depends(get_db)
) -> dict[str, bool]:
    user = session.execute(select(User).where(User.username == username)).scalar_one_or_none()
    if user is None:
        raise HTTPException(404, "no such user")
    if user.id == owner.id:
        raise HTTPException(400, "you cannot disable yourself")
    user.disabled = body.disabled
    if body.disabled:
        user.sessions_valid_after = datetime.now(UTC)
    audit.record(
        session,
        actor=f"user:{owner.username}",
        event="user_disabled" if body.disabled else "user_enabled",
        entity="user",
        entity_id=username,
        data={},
    )
    return {"disabled": user.disabled}


@app.post("/api/users")
def create_user(
    body: NewUser, owner: User = Depends(owner_only), session: Session = Depends(get_db)
) -> dict[str, str]:
    if body.role not in {"billing", "coder", "owner", "operator"} or len(body.password) < 12:
        raise HTTPException(
            400, "role must be billing, coder, owner or operator; password at least 12 characters"
        )
    if session.execute(select(User.id).where(User.username == body.username)).first():
        raise HTTPException(409, "username taken")
    session.add(User(username=body.username, role=body.role, password_hash=passwords.hash(body.password)))
    audit.record(
        session,
        actor=f"user:{owner.username}",
        event="user_created",
        entity="user",
        entity_id=body.username,
        data={"role": body.role},
    )
    return {"username": body.username, "role": body.role}


# ---------------------------------------------------------------- queues and cases


def _summary(case: ClaimCase) -> dict[str, Any]:
    open_findings = [f for f in case.findings if f.status == "open"]
    return {
        "id": case.id,
        "claim": case.claim_identifier,
        "encounter": case.encounter,
        "payer": case.payer_license,
        "doctor": case.doctor_license,
        "service_date": case.service_date.isoformat(),
        "state": case.state,
        "total": str(case.total),
        "reasons": case.predicted_reasons,
        "blocking": sum(f.severity == "block" for f in open_findings),
        "warnings": sum(f.severity == "warn" for f in open_findings),
        "deadline": case.deadline_at.isoformat() if case.deadline_at else None,
        "escalation": case.escalation_reason,
    }


@app.get("/api/queue")
def queue(
    state: str | None = None,
    _: User = Depends(current_user),
    session: Session = Depends(get_db),
) -> dict[str, Any]:
    counts = dict(
        session.execute(select(ClaimCase.state, func.count(ClaimCase.id)).group_by(ClaimCase.state)).all()
    )
    query = select(ClaimCase).where(ClaimCase.state.in_([s.value for s in WORK_STATES]))
    if state:
        if state not in {s.value for s in WORK_STATES}:
            raise HTTPException(400, f"unknown state {state}")
        query = select(ClaimCase).where(ClaimCase.state == state)
    cases = session.execute(
        query.order_by(ClaimCase.deadline_at.asc().nulls_last(), ClaimCase.id).limit(500)
    ).scalars()
    return {"counts": counts, "cases": [_summary(c) for c in cases]}


def _proposal(p: Proposal) -> dict[str, Any]:
    return {
        "id": p.id,
        "case_id": p.case_id,
        "action": p.action_type,
        "payload": p.payload,
        "source": p.source,
        "rationale": p.rationale,
        "confidence": p.confidence,
        "outcome": p.outcome,
        "reasons": p.reasons,
        "approver_role": p.approver_role,
        "approvals_needed": p.approvals_needed,
        "approvals": [{"role": a.role, "decision": a.decision, "user_id": a.user_id} for a in p.approvals],
        "value_delta": str(p.value_delta),
        "status": p.status,
        "staff_verdict": p.staff_verdict,
        "result": p.result,
        "created_at": p.created_at.isoformat() if p.created_at else None,
    }


def _case_or_404(session: Session, case_id: int) -> ClaimCase:
    case = session.get(ClaimCase, case_id)
    if case is None:
        raise HTTPException(404, "case not found")
    return case


@app.get("/api/cases/{case_id}")
def case_detail(
    case_id: int, user: User = Depends(current_user), session: Session = Depends(get_db)
) -> dict[str, Any]:
    case = _case_or_404(session, case_id)
    detail: dict[str, Any] = {"case": _summary(case)}
    if user.role == "operator":
        # IT support sees that the system works, not the patient: no note, claim, drafts or messages.
        detail["restricted_findings"] = [
            {"rule": f.rule_id, "reason": f.reason_code, "severity": f.severity, "status": f.status}
            for f in case.findings
        ]
        detail["restricted"] = True
        return detail
    if case.state == CaseState.SKIPPED_PAYER.value:
        detail["skip_reason"] = case.skip_reason
        return detail  # nothing else was stored
    try:
        claim = parse_claim(case.bundle)
        detail["claim"] = {
            "patient": claim.patient.id,
            "gender": claim.patient.gender,
            "age": claim.age_on(claim.service_date()),
            "specialty": claim.practitioner.specialty,
            "diagnoses": [d.model_dump(mode="json") for d in claim.diagnoses],
            "items": [i.model_dump(mode="json") for i in claim.items],
            "supporting_info": [i.model_dump(mode="json") for i in claim.supporting_info],
            "preauth_refs": claim.preauth_refs,
        }
    except BundleError as exc:
        detail["claim_error"] = str(exc)
    detail["note"] = case.note_text
    detail["findings"] = [
        {
            "id": f.id,
            "source": f.source,
            "rule": f.rule_id,
            "reason": f.reason_code,
            "severity": f.severity,
            "message": f.message,
            "item": f.item_sequence,
            "evidence": f.evidence,
            "status": f.status,
        }
        for f in case.findings
    ]
    proposals = session.execute(
        select(Proposal).where(Proposal.case_id == case.id).order_by(Proposal.id)
    ).scalars()
    detail["proposals"] = [_proposal(p) for p in proposals]
    messages = session.execute(
        select(Message).where(Message.case_id == case.id).order_by(Message.id)
    ).scalars()
    detail["messages"] = [
        {"direction": m.direction, "channel": m.channel, "body": m.body, "at": m.created_at.isoformat()}
        for m in messages
    ]
    drafts = session.execute(select(Draft).where(Draft.case_id == case.id).order_by(Draft.id)).scalars()
    detail["drafts"] = [
        {"id": d.id, "kind": d.kind, "text": d.text, "reason_codes": d.reason_codes} for d in drafts
    ]
    trail = session.execute(
        select(AuditEntry)
        .where(AuditEntry.entity == "case", AuditEntry.entity_id == str(case.id))
        .order_by(AuditEntry.id)
    ).scalars()
    detail["audit"] = [
        {"at": a.ts.isoformat(), "actor": a.actor, "event": a.event, "data": a.data} for a in trail
    ]
    return detail


@app.post("/api/cases/{case_id}/recheck")
def recheck(
    case_id: int, user: User = Depends(billing), svc: Services = Depends(get_services)
) -> dict[str, Any]:
    case = _case_or_404(svc.session, case_id)
    check_case(svc, case)
    return _summary(case)


@app.post("/api/cases/{case_id}/sent")
def mark_sent(
    case_id: int, user: User = Depends(billing), svc: Services = Depends(get_services)
) -> dict[str, Any]:
    """Staff confirm they sent the claim from the HIS. ClaimMend never sends it."""
    case = _case_or_404(svc.session, case_id)
    if not apply_event(svc, case, CaseEvent.SENT_BY_STAFF, f"user:{user.username}"):
        raise HTTPException(409, f"case is {case.state}; only ready cases can be marked sent")
    if case.sent_at is not None:
        case.resubmissions += 1
    case.sent_at = svc.now
    return _summary(case)


@app.get("/api/skipped")
def skipped(_: User = Depends(current_user), session: Session = Depends(get_db)) -> dict[str, Any]:
    rows = session.execute(
        select(ClaimCase)
        .where(ClaimCase.state == CaseState.SKIPPED_PAYER.value)
        .order_by(ClaimCase.id.desc())
        .limit(500)
    ).scalars()
    return {
        "cases": [
            {
                "id": c.id,
                "claim": c.claim_identifier,
                "payer": c.payer_license,
                "service_date": c.service_date.isoformat(),
                "reason": c.skip_reason,
            }
            for c in rows
        ]
    }


# ---------------------------------------------------------------- proposals and approvals


@app.get("/api/proposals")
def list_proposals(
    state: str = "pending", _: User = Depends(current_user), session: Session = Depends(get_db)
) -> list[dict[str, Any]]:
    rows = session.execute(
        select(Proposal).where(Proposal.status == state).order_by(Proposal.id).limit(500)
    ).scalars()
    return [_proposal(p) for p in rows]


class Decision(BaseModel):
    approve: bool
    comment: str = ""


def _proposal_or_404(session: Session, proposal_id: int) -> Proposal:
    proposal = session.get(Proposal, proposal_id)
    if proposal is None:
        raise HTTPException(404, "proposal not found")
    return proposal


@app.post("/api/proposals/{proposal_id}/decide")
def decide(
    proposal_id: int, body: Decision, user: User = Depends(billing), svc: Services = Depends(get_services)
) -> dict[str, Any]:
    proposal = _proposal_or_404(svc.session, proposal_id)
    try:
        approvals.decide(svc, proposal, user, approve=body.approve, comment=body.comment)
    except approvals.ApprovalError as exc:
        raise HTTPException(403, str(exc)) from exc
    return _proposal(proposal)


class Verdict(BaseModel):
    verdict: str  # agree | disagree | critical


@app.post("/api/proposals/{proposal_id}/verdict")
def verdict(
    proposal_id: int, body: Verdict, user: User = Depends(billing), svc: Services = Depends(get_services)
) -> dict[str, Any]:
    proposal = _proposal_or_404(svc.session, proposal_id)
    try:
        approvals.record_verdict(svc, proposal, user, body.verdict)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    return _proposal(proposal)


# ---------------------------------------------------------------- HIS intake


@app.post("/api/his/poll")
def poll(user: User = Depends(billing), svc: Services = Depends(get_services)) -> dict[str, int]:
    """Read what the HIS has exported since the last poll (the worker does this on a timer too)."""
    try:
        return poll_his(svc)
    except IntakeError as exc:
        raise HTTPException(502, str(exc)) from exc


# ---------------------------------------------------------------- reports


@app.get("/api/reports/summary")
def report(
    days: int = 30, _: User = Depends(current_user), svc: Services = Depends(get_services)
) -> dict[str, Any]:
    return reports.summary(svc.session, svc.profile, svc.now, days=max(1, min(days, 365)))


# ---------------------------------------------------------------- learned insurer rules


@app.get("/api/learned")
def learned(_: User = Depends(current_user), session: Session = Depends(get_db)) -> list[dict[str, Any]]:
    rows = session.execute(select(LearnedRule).order_by(LearnedRule.id)).scalars()
    return [
        {
            "id": r.id,
            "payer": r.payer_license,
            "rule": r.rule_id,
            "params": r.definition.get("params", {}),
            "why": r.definition.get("why", ""),
            "cases": r.evidence_cases,
            "status": r.status,
            "version": r.version,
        }
        for r in rows
    ]


@app.post("/api/learned/{rule_id}/decide")
def decide_learned(
    rule_id: int, body: Decision, owner: User = Depends(owner_only), svc: Services = Depends(get_services)
) -> dict[str, str]:
    rule = svc.session.get(LearnedRule, rule_id)
    if rule is None:
        raise HTTPException(404, "learned rule not found")
    try:
        triage.decide_learned(svc, rule, body.approve, f"user:{owner.username}", owner.id)
    except triage.TriageError as exc:
        raise HTTPException(409, str(exc)) from exc
    return {"status": rule.status}


# ---------------------------------------------------------------- owner settings and audit


@app.get("/api/settings")
def get_runtime_settings(
    _: User = Depends(current_user), svc: Services = Depends(get_services)
) -> dict[str, Any]:
    levels = runtime.autonomy_levels(svc.session, svc.profile)
    return {
        "kill_switch": runtime.kill_switch_on(svc.session),
        "autonomy": {k: int(v) for k, v in levels.items() if TIERS[k] is not Tier.INTERNAL},
        "payers": [p.model_dump(mode="json") for p in svc.allow_list.payers],
        "payer_list_version": svc.allow_list.version,
        "clinic": svc.profile.clinic_name,
    }


class KillSwitch(BaseModel):
    on: bool


@app.post("/api/settings/kill-switch")
def kill_switch(
    body: KillSwitch, owner: User = Depends(owner_only), svc: Services = Depends(get_services)
) -> dict[str, bool]:
    runtime.set_kill_switch(svc.session, body.on, f"user:{owner.username}", svc.now)
    return {"kill_switch": body.on}


class AutonomyChange(BaseModel):
    action: str
    level: int


@app.post("/api/settings/autonomy")
def autonomy(
    body: AutonomyChange, owner: User = Depends(owner_only), svc: Services = Depends(get_services)
) -> dict[str, Any]:
    try:
        applied = runtime.set_autonomy(
            svc.session, body.action, body.level, f"user:{owner.username}", svc.now
        )
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    return {"action": body.action, "requested": body.level, "applied": int(applied)}


@app.get("/api/audit/verify")
def verify_audit(_: User = Depends(owner_only), session: Session = Depends(get_db)) -> dict[str, Any]:
    report = audit.verify_chain(session)
    return {
        "ok": report.ok,
        "checked": report.checked,
        "first_bad_id": report.first_bad_id,
        "reason": report.reason,
    }


# ---------------------------------------------------------------- the web app


if WEB_DIST.is_dir():
    app.mount("/assets", StaticFiles(directory=WEB_DIST / "assets"), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    def spa(path: str) -> FileResponse:
        target = WEB_DIST / path
        if path and target.is_file() and WEB_DIST in target.resolve().parents:
            return FileResponse(target)
        return FileResponse(WEB_DIST / "index.html")
