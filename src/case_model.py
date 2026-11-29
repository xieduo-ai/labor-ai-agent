"""案件对象模型：把一次咨询/审查/计算沉淀成可续办、可核验的案件档案。

设计原则
--------
1. 每个结论都能回答三个问题：依据哪条、事实从哪来、数字怎么算。
2. 事实与证据分离：事实是「发生了什么」，证据是「拿什么证明」。
3. 焦点、要件、证据、期限、金额、文书都是案件的一等公民，不再散落在 prompt 里。
4. 枚举统一用字符串值，便于 JSON 落库、API 传输和前端渲染。

这层只描述结构，不做判断；判断分别由 issue_taxonomy（焦点/要件）、
deadlines（期限）、compensation（金额）负责，避免把法律规则写进模型层。
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass, field, fields, is_dataclass
from datetime import date, datetime
from enum import Enum
from typing import Any


# ---------- 枚举 ----------

class PartyRole(str, Enum):
    EMPLOYEE = "employee"
    EMPLOYER = "employer"
    DISPATCH_UNIT = "dispatch_unit"          # 劳务派遣单位
    ACTUAL_EMPLOYER = "actual_employer"      # 实际用工单位 / 用工主体责任方
    OTHER = "other"


class FactStatus(str, Enum):
    STATED = "stated"            # 用户明确陈述，尚未有材料印证
    CONFIRMED = "confirmed"      # 有合同/流水/记录等材料印证
    DISPUTED = "disputed"        # 双方陈述或材料冲突
    DERIVED = "derived"          # 由规则或计算推导得出
    MISSING = "missing"          # 尚未提供


class IssueStatus(str, Enum):
    CANDIDATE = "candidate"      # 已识别，待核对
    SUPPORTED = "supported"      # 要件基本满足
    PARTIAL = "partial"          # 部分要件满足
    UNSUPPORTED = "unsupported"  # 要件不足
    EXCLUDED = "excluded"        # 不适用（主体/时效/情形不符）


class ElementStatus(str, Enum):
    SATISFIED = "satisfied"
    MISSING = "missing"
    DISPUTED = "disputed"
    UNKNOWN = "unknown"
    NOT_REQUIRED = "not_required"


class Burden(str, Enum):
    CLAIMANT = "claimant"
    EMPLOYER = "employer"
    SHARED = "shared"


class EvidenceStatus(str, Enum):
    POSSESSED = "possessed"      # 当事人已持有
    MISSING = "missing"          # 缺失，需要补
    DISPUTED = "disputed"        # 真实性/证明力有争议
    NOT_NEEDED = "not_needed"


class DeadlineStatus(str, Enum):
    PENDING = "pending"
    URGENT = "urgent"
    EXPIRED = "expired"
    MET = "met"
    UNKNOWN = "unknown"
    NOT_APPLICABLE = "not_applicable"


class RiskLevel(str, Enum):
    HIGH = "高"
    MEDIUM = "中"
    LOW = "低"
    NONE = "无"


class DocumentType(str, Enum):
    ARBITRATION_APPLICATION = "arbitration_application"
    EVIDENCE_LIST = "evidence_list"
    FORCED_RESIGNATION_NOTICE = "forced_resignation_notice"
    LABOR_INSPECTION_COMPLAINT = "labor_inspection_complaint"
    DEMAND_LETTER = "demand_letter"
    REVIEW_REPORT = "review_report"
    CONTRACT_REDLINE = "contract_redline"
    POLICY_REMEDIATION = "policy_remediation"


class DocumentStatus(str, Enum):
    DRAFT = "draft"
    REVIEWED = "reviewed"
    FINAL = "final"


# ---------- 序列化 ----------

def _dump(value: Any) -> Any:
    """递归转成 JSON 可序列化结构；枚举取 value，日期取 ISO 字符串。"""
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    if is_dataclass(value):
        return {f.name: _dump(getattr(value, f.name)) for f in fields(value)}
    if isinstance(value, dict):
        return {str(k): _dump(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_dump(v) for v in value]
    return value


def _to_date(value: str | None) -> date | None:
    return date.fromisoformat(value) if value else None


def _to_datetime(value: str | None) -> datetime:
    return datetime.fromisoformat(value) if value else datetime.now()


class _DictMixin:
    def to_dict(self) -> dict[str, Any]:
        return _dump(self)


# ---------- 基础对象 ----------

@dataclass
class Provenance(_DictMixin):
    """事实/文本的来源。模型生成的内容不得伪装成用户陈述。"""
    source: str = "user"        # user / document / rule / model / calc
    turn: int | None = None
    quote: str = ""
    document_id: str = ""
    verified: bool | None = None

    @classmethod
    def from_dict(cls, data: dict) -> "Provenance":
        return cls(**{k: data.get(k) for k in ("source", "turn", "quote", "document_id", "verified")})


@dataclass
class Party(_DictMixin):
    party_id: str
    role: PartyRole
    name: str = ""
    credit_code: str = ""
    address: str = ""
    contact: str = ""
    notes: str = ""

    @classmethod
    def from_dict(cls, data: dict) -> "Party":
        return cls(
            party_id=data.get("party_id", ""),
            role=PartyRole(data.get("role", "other")),
            name=data.get("name", ""),
            credit_code=data.get("credit_code", ""),
            address=data.get("address", ""),
            contact=data.get("contact", ""),
            notes=data.get("notes", ""),
        )


@dataclass
class Event(_DictMixin):
    event_id: str
    date: date | None
    label: str
    description: str = ""
    provenance: Provenance = field(default_factory=Provenance)
    source_document: str = ""

    @classmethod
    def from_dict(cls, data: dict) -> "Event":
        return cls(
            event_id=data.get("event_id", ""),
            date=_to_date(data.get("date")),
            label=data.get("label", ""),
            description=data.get("description", ""),
            provenance=Provenance.from_dict(data.get("provenance") or {}),
            source_document=data.get("source_document", ""),
        )


@dataclass
class Fact(_DictMixin):
    """一个可被追问、可被引用、可被计算的事实槽位。"""
    key: str
    label: str
    value: Any = None
    unit: str = ""
    status: FactStatus = FactStatus.MISSING
    provenance: Provenance = field(default_factory=Provenance)
    notes: str = ""

    @classmethod
    def from_dict(cls, data: dict) -> "Fact":
        return cls(
            key=data.get("key", ""),
            label=data.get("label", ""),
            value=data.get("value"),
            unit=data.get("unit", ""),
            status=FactStatus(data.get("status", "missing")),
            provenance=Provenance.from_dict(data.get("provenance") or {}),
            notes=data.get("notes", ""),
        )


@dataclass(frozen=True)
class ArticleRef(_DictMixin):
    """一条法条引用。quote 为空时由知识库按 law+article 反查原文。"""
    law: str
    article: str
    quote: str = ""
    role: str = "basis"  # basis / procedure / remedy / jurisdiction / evidence

    @classmethod
    def from_dict(cls, data: dict) -> "ArticleRef":
        return cls(
            law=data.get("law", ""),
            article=data.get("article", ""),
            quote=data.get("quote", ""),
            role=data.get("role", "basis"),
        )


# ---------- 案件内的判断对象 ----------

@dataclass
class Element(_DictMixin):
    """构成要件。status 由事实+证据共同决定，不由模型自由填写。"""
    key: str
    label: str
    required: bool = True
    status: ElementStatus = ElementStatus.UNKNOWN
    burden: Burden = Burden.CLAIMANT
    fact_keys: list[str] = field(default_factory=list)
    evidence_keys: list[str] = field(default_factory=list)
    finding: str = ""
    note: str = ""

    @classmethod
    def from_dict(cls, data: dict) -> "Element":
        return cls(
            key=data.get("key", ""),
            label=data.get("label", ""),
            required=bool(data.get("required", True)),
            status=ElementStatus(data.get("status", "unknown")),
            burden=Burden(data.get("burden", "claimant")),
            fact_keys=list(data.get("fact_keys") or []),
            evidence_keys=list(data.get("evidence_keys") or []),
            finding=data.get("finding", ""),
            note=data.get("note", ""),
        )


@dataclass
class Evidence(_DictMixin):
    key: str
    label: str
    kind: str = "document"  # document / record / witness / expert / electronic
    status: EvidenceStatus = EvidenceStatus.MISSING
    proves: list[str] = field(default_factory=list)  # 证明哪些 element
    source: str = ""
    note: str = ""

    @classmethod
    def from_dict(cls, data: dict) -> "Evidence":
        return cls(
            key=data.get("key", ""),
            label=data.get("label", ""),
            kind=data.get("kind", "document"),
            status=EvidenceStatus(data.get("status", "missing")),
            proves=list(data.get("proves") or []),
            source=data.get("source", ""),
            note=data.get("note", ""),
        )


@dataclass
class Issue(_DictMixin):
    issue_id: str
    key: str
    label: str
    claim_type: str = ""
    status: IssueStatus = IssueStatus.CANDIDATE
    risk_level: RiskLevel = RiskLevel.NONE
    alternative_group: str = ""  # 同一组救济只能择一主张，金额不能相加
    summary: str = ""
    elements: list[Element] = field(default_factory=list)
    evidence: list[Evidence] = field(default_factory=list)
    articles: list[ArticleRef] = field(default_factory=list)
    deadline_keys: list[str] = field(default_factory=list)
    amount_ids: list[str] = field(default_factory=list)
    conclusion: str = ""
    missing_facts: list[str] = field(default_factory=list)
    notes: str = ""

    @classmethod
    def from_dict(cls, data: dict) -> "Issue":
        return cls(
            issue_id=data.get("issue_id", ""),
            key=data.get("key", ""),
            label=data.get("label", ""),
            claim_type=data.get("claim_type", ""),
            status=IssueStatus(data.get("status", "candidate")),
            risk_level=RiskLevel(data.get("risk_level", "无")),
            alternative_group=data.get("alternative_group", ""),
            summary=data.get("summary", ""),
            elements=[Element.from_dict(x) for x in (data.get("elements") or [])],
            evidence=[Evidence.from_dict(x) for x in (data.get("evidence") or [])],
            articles=[ArticleRef.from_dict(x) for x in (data.get("articles") or [])],
            deadline_keys=list(data.get("deadline_keys") or []),
            amount_ids=list(data.get("amount_ids") or []),
            conclusion=data.get("conclusion", ""),
            missing_facts=list(data.get("missing_facts") or []),
            notes=data.get("notes", ""),
        )


@dataclass
class Deadline(_DictMixin):
    deadline_id: str
    rule_key: str
    label: str
    base_event: str = ""
    base_date: date | None = None
    duration: int | None = None
    unit: str = "day"
    due_date: date | None = None
    status: DeadlineStatus = DeadlineStatus.UNKNOWN
    days_left: int | None = None
    articles: list[ArticleRef] = field(default_factory=list)
    note: str = ""

    @classmethod
    def from_dict(cls, data: dict) -> "Deadline":
        return cls(
            deadline_id=data.get("deadline_id", ""),
            rule_key=data.get("rule_key", ""),
            label=data.get("label", ""),
            base_event=data.get("base_event", ""),
            base_date=_to_date(data.get("base_date")),
            duration=data.get("duration"),
            unit=data.get("unit", "day"),
            due_date=_to_date(data.get("due_date")),
            status=DeadlineStatus(data.get("status", "unknown")),
            days_left=data.get("days_left"),
            articles=[ArticleRef.from_dict(x) for x in (data.get("articles") or [])],
            note=data.get("note", ""),
        )


@dataclass
class Amount(_DictMixin):
    amount_id: str
    scenario: str
    label: str
    inputs: dict[str, Any] = field(default_factory=dict)
    result: float | None = None
    formula: str = ""
    breakdown: list[dict] = field(default_factory=list)
    articles: list[ArticleRef] = field(default_factory=list)
    status: str = "estimated"  # estimated / final / blocked
    note: str = ""

    @classmethod
    def from_dict(cls, data: dict) -> "Amount":
        return cls(
            amount_id=data.get("amount_id", ""),
            scenario=data.get("scenario", ""),
            label=data.get("label", ""),
            inputs=dict(data.get("inputs") or {}),
            result=data.get("result"),
            formula=data.get("formula", ""),
            breakdown=list(data.get("breakdown") or []),
            articles=[ArticleRef.from_dict(x) for x in (data.get("articles") or [])],
            status=data.get("status", "estimated"),
            note=data.get("note", ""),
        )


@dataclass
class Jurisdiction(_DictMixin):
    region: str = ""
    contract_performance_place: str = ""
    employer_location: str = ""
    chosen: str = ""
    articles: list[ArticleRef] = field(default_factory=list)
    note: str = ""

    @classmethod
    def from_dict(cls, data: dict) -> "Jurisdiction":
        return cls(
            region=data.get("region", ""),
            contract_performance_place=data.get("contract_performance_place", ""),
            employer_location=data.get("employer_location", ""),
            chosen=data.get("chosen", ""),
            articles=[ArticleRef.from_dict(x) for x in (data.get("articles") or [])],
            note=data.get("note", ""),
        )


@dataclass
class Document(_DictMixin):
    document_id: str
    doc_type: DocumentType
    title: str
    content: str = ""
    citations: list[ArticleRef] = field(default_factory=list)
    version: int = 1
    status: DocumentStatus = DocumentStatus.DRAFT
    created_at: datetime = field(default_factory=datetime.now)
    notes: str = ""

    @classmethod
    def from_dict(cls, data: dict) -> "Document":
        return cls(
            document_id=data.get("document_id", ""),
            doc_type=DocumentType(data.get("doc_type", "arbitration_application")),
            title=data.get("title", ""),
            content=data.get("content", ""),
            citations=[ArticleRef.from_dict(x) for x in (data.get("citations") or [])],
            version=int(data.get("version", 1)),
            status=DocumentStatus(data.get("status", "draft")),
            created_at=_to_datetime(data.get("created_at")),
            notes=data.get("notes", ""),
        )


@dataclass
class AuditEntry(_DictMixin):
    at: datetime
    action: str
    detail: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_dict(cls, data: dict) -> "AuditEntry":
        return cls(
            at=_to_datetime(data.get("at")),
            action=data.get("action", ""),
            detail=dict(data.get("detail") or {}),
        )


# ---------- 案件聚合根 ----------

@dataclass
class Case(_DictMixin):
    case_id: str
    title: str = ""
    status: str = "draft"            # draft / analyzed / documented / archived
    region: str = ""
    relationship: str = ""            # 劳动关系/劳务/派遣/挂靠等摘要
    dispute_summary: str = ""
    parties: list[Party] = field(default_factory=list)
    events: list[Event] = field(default_factory=list)
    facts: dict[str, Fact] = field(default_factory=dict)
    issues: list[Issue] = field(default_factory=list)
    deadlines: list[Deadline] = field(default_factory=list)
    amounts: list[Amount] = field(default_factory=list)
    jurisdiction: Jurisdiction = field(default_factory=Jurisdiction)
    documents: list[Document] = field(default_factory=list)
    audit: list[AuditEntry] = field(default_factory=list)
    created_at: datetime = field(default_factory=datetime.now)
    updated_at: datetime = field(default_factory=datetime.now)
    notes: str = ""

    @classmethod
    def new(cls, title: str = "", region: str = "") -> "Case":
        now = datetime.now()
        return cls(
            case_id=f"case_{uuid.uuid4().hex[:12]}",
            title=title,
            region=region,
            created_at=now,
            updated_at=now,
        )

    def touch(self) -> None:
        self.updated_at = datetime.now()

    def add_issue(self, issue: Issue) -> Issue:
        self.issues.append(issue)
        self.touch()
        return issue

    def get_issue(self, key: str) -> Issue | None:
        return next((i for i in self.issues if i.key == key), None)

    def add_deadline(self, deadline: Deadline) -> Deadline:
        self.deadlines.append(deadline)
        self.touch()
        return deadline

    def add_amount(self, amount: Amount) -> Amount:
        self.amounts.append(amount)
        self.touch()
        return amount

    def summary(self) -> dict[str, Any]:
        return {
            "case_id": self.case_id,
            "title": self.title,
            "region": self.region,
            "issues": len(self.issues),
            "supported": sum(i.status == IssueStatus.SUPPORTED for i in self.issues),
            "partial": sum(i.status == IssueStatus.PARTIAL for i in self.issues),
            "unsupported": sum(i.status == IssueStatus.UNSUPPORTED for i in self.issues),
            "missing_facts": sorted({k for i in self.issues for k in i.missing_facts}),
            "deadlines": len(self.deadlines),
            "urgent": sum(d.status == DeadlineStatus.URGENT for d in self.deadlines),
            "amounts": len(self.amounts),
            "documents": len(self.documents),
            "updated_at": self.updated_at.isoformat(),
        }

    @classmethod
    def from_dict(cls, data: dict) -> "Case":
        return cls(
            case_id=data.get("case_id", ""),
            title=data.get("title", ""),
            status=data.get("status", "draft"),
            region=data.get("region", ""),
            relationship=data.get("relationship", ""),
            dispute_summary=data.get("dispute_summary", ""),
            parties=[Party.from_dict(x) for x in (data.get("parties") or [])],
            events=[Event.from_dict(x) for x in (data.get("events") or [])],
            facts={k: Fact.from_dict(v) for k, v in (data.get("facts") or {}).items()},
            issues=[Issue.from_dict(x) for x in (data.get("issues") or [])],
            deadlines=[Deadline.from_dict(x) for x in (data.get("deadlines") or [])],
            amounts=[Amount.from_dict(x) for x in (data.get("amounts") or [])],
            jurisdiction=Jurisdiction.from_dict(data.get("jurisdiction") or {}),
            documents=[Document.from_dict(x) for x in (data.get("documents") or [])],
            audit=[AuditEntry.from_dict(x) for x in (data.get("audit") or [])],
            created_at=_to_datetime(data.get("created_at")),
            updated_at=_to_datetime(data.get("updated_at")),
            notes=data.get("notes", ""),
        )


if __name__ == "__main__":
    case = Case.new(title="试用期超期 + 未签合同", region="湖北")
    case.facts["monthly_wage"] = Fact(
        key="monthly_wage", label="月薪", value=8000, unit="元",
        status=FactStatus.STATED,
    )
    case.add_issue(Issue(
        issue_id="issue_1", key="probation", label="试用期超期",
        claim_type="contract", risk_level=RiskLevel.HIGH,
    ))
    print(case.summary())
    print(case.to_dict()["issues"][0]["risk_level"])
