"""
Process template router: list, retrieve, create, and seed built-in templates.
"""

import asyncio
import logging
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.models import ProcessTemplate, User
from app.api.deps import get_current_active_user, require_admin, require_analyst

logger = logging.getLogger(__name__)

router = APIRouter()


# -- Inline schemas for templates --

class TemplateCreate(BaseModel):
    name: str = Field(..., min_length=1, description="Template name")
    category: str = Field(..., min_length=1, description="Template category")
    description: str | None = Field(default=None, description="Template description")
    reference_model: dict = Field(default={}, description="Reference process model")
    expected_activities: list[str] = Field(default=[], description="Expected activities in order")
    kpis: list[dict] = Field(default=[], description="KPI definitions")
    anti_patterns: list[dict] = Field(default=[], description="Anti-pattern definitions")


class TemplateResponse(BaseModel):
    id: UUID
    name: str
    category: str
    description: str | None = None
    reference_model: dict = {}
    expected_activities: list[str] = []
    kpis: list[dict] = []
    anti_patterns: list[dict] = []
    is_builtin: bool = False
    created_at: object = None

    class Config:
        from_attributes = True


@router.get("", response_model=list[TemplateResponse])
async def list_templates(
    category: str | None = Query(default=None, description="Filter by category"),
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
    db: AsyncSession = Depends(get_db),
    _current_user: User = Depends(get_current_active_user),
):
    """List all process templates, optionally filtered by category."""
    query = select(ProcessTemplate)
    if category is not None:
        query = query.where(ProcessTemplate.category == category)
    query = query.order_by(ProcessTemplate.name).limit(limit).offset(offset)

    result = await db.execute(query)
    templates = result.scalars().all()
    return templates


@router.get("/{template_id}", response_model=TemplateResponse)
async def get_template(
    template_id: UUID,
    db: AsyncSession = Depends(get_db),
    _current_user: User = Depends(get_current_active_user),
):
    """Get a process template by ID."""
    result = await db.execute(
        select(ProcessTemplate).where(ProcessTemplate.id == template_id)
    )
    template = result.scalar_one_or_none()
    if template is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Template not found"
        )
    return template


@router.post("", response_model=TemplateResponse, status_code=status.HTTP_201_CREATED)
async def create_template(
    body: TemplateCreate,
    db: AsyncSession = Depends(get_db),
    _current_user: User = Depends(require_analyst),
):
    """Create a custom process template. Requires analyst or admin role."""
    template = ProcessTemplate(
        name=body.name,
        category=body.category,
        description=body.description,
        reference_model=body.reference_model,
        expected_activities=body.expected_activities,
        kpis=body.kpis,
        anti_patterns=body.anti_patterns,
        is_builtin=False,
    )
    db.add(template)
    await db.commit()
    await db.refresh(template)
    return template


@router.post("/seed", status_code=status.HTTP_201_CREATED)
async def seed_templates(
    db: AsyncSession = Depends(get_db),
    _admin: User = Depends(require_admin),
):
    """
    Seed the database with built-in process templates. Admin only.
    Skips templates that already exist (matched by name).
    """
    builtin_templates = [
        {
            "name": "Order-to-Cash (O2C)",
            "category": "finance",
            "description": "Standard order-to-cash business process covering order creation through payment receipt.",
            "expected_activities": [
                "Create Order",
                "Approve Order",
                "Pick Items",
                "Ship Items",
                "Invoice",
                "Payment Received",
            ],
            "kpis": [
                {
                    "name": "Order Cycle Time",
                    "metric": "avg_cycle_time",
                    "target": 72,
                    "unit": "hours",
                },
                {
                    "name": "On-Time Delivery",
                    "metric": "sla_compliance",
                    "target": 95,
                    "unit": "percent",
                },
            ],
            "anti_patterns": [
                {
                    "name": "Rework Loop",
                    "pattern": "repeated_activity",
                    "description": "Order requires multiple approvals",
                },
                {
                    "name": "Skipped Shipping",
                    "pattern": "missing_activity",
                    "activity": "Ship Items",
                    "description": "Items invoiced without shipping confirmation",
                },
            ],
        },
        {
            "name": "Purchase-to-Pay (P2P)",
            "category": "finance",
            "description": "Purchase-to-pay process from requisition through payment.",
            "expected_activities": [
                "Create Purchase Requisition",
                "Approve Requisition",
                "Create Purchase Order",
                "Receive Goods",
                "Receive Invoice",
                "Process Payment",
            ],
            "kpis": [
                {
                    "name": "Procurement Cycle Time",
                    "metric": "avg_cycle_time",
                    "target": 168,
                    "unit": "hours",
                },
                {
                    "name": "Maverick Buying Rate",
                    "metric": "rework_rate",
                    "target": 5,
                    "unit": "percent",
                },
            ],
            "anti_patterns": [
                {
                    "name": "Approval Bypass",
                    "pattern": "missing_activity",
                    "activity": "Approve Requisition",
                    "description": "Purchase made without requisition approval",
                },
                {
                    "name": "Invoice Before Receipt",
                    "pattern": "wrong_order",
                    "activities": ["Receive Invoice", "Receive Goods"],
                    "description": "Invoice processed before goods are received",
                },
            ],
        },
        {
            "name": "Incident Management (ITSM)",
            "category": "it",
            "description": "IT service management incident resolution process.",
            "expected_activities": [
                "Open Incident",
                "Classify",
                "Assign",
                "Investigate",
                "Resolve",
                "Close",
            ],
            "kpis": [
                {
                    "name": "Mean Time to Resolve",
                    "metric": "avg_cycle_time",
                    "target": 24,
                    "unit": "hours",
                },
                {
                    "name": "First-Contact Resolution Rate",
                    "metric": "sla_compliance",
                    "target": 70,
                    "unit": "percent",
                },
            ],
            "anti_patterns": [
                {
                    "name": "Escalation Loop",
                    "pattern": "repeated_activity",
                    "description": "Incident reassigned multiple times without resolution",
                },
                {
                    "name": "Skipped Classification",
                    "pattern": "missing_activity",
                    "activity": "Classify",
                    "description": "Incident assigned without proper classification",
                },
            ],
        },
        {
            "name": "Customer Support",
            "category": "support",
            "description": "Customer support ticket lifecycle from creation to closure.",
            "expected_activities": [
                "Ticket Created",
                "Assign Agent",
                "First Response",
                "Investigation",
                "Resolution",
                "Customer Confirmation",
                "Close Ticket",
            ],
            "kpis": [
                {
                    "name": "First Response Time",
                    "metric": "avg_cycle_time",
                    "target": 4,
                    "unit": "hours",
                },
                {
                    "name": "Customer Satisfaction",
                    "metric": "sla_compliance",
                    "target": 90,
                    "unit": "percent",
                },
            ],
            "anti_patterns": [
                {
                    "name": "Ping-Pong Reassignment",
                    "pattern": "repeated_activity",
                    "description": "Ticket reassigned between agents multiple times",
                },
                {
                    "name": "Missing Confirmation",
                    "pattern": "missing_activity",
                    "activity": "Customer Confirmation",
                    "description": "Ticket closed without customer confirmation",
                },
            ],
        },
        {
            "name": "Employee Onboarding",
            "category": "hr",
            "description": "New employee onboarding process from offer acceptance through first review.",
            "expected_activities": [
                "Offer Accepted",
                "Background Check",
                "IT Setup",
                "Orientation",
                "Training",
                "First Review",
            ],
            "kpis": [
                {
                    "name": "Onboarding Cycle Time",
                    "metric": "avg_cycle_time",
                    "target": 336,
                    "unit": "hours",
                },
                {
                    "name": "Completion Rate",
                    "metric": "sla_compliance",
                    "target": 95,
                    "unit": "percent",
                },
            ],
            "anti_patterns": [
                {
                    "name": "Skipped Background Check",
                    "pattern": "missing_activity",
                    "activity": "Background Check",
                    "description": "Employee starts without completed background check",
                },
                {
                    "name": "Delayed IT Setup",
                    "pattern": "wrong_order",
                    "activities": ["IT Setup", "Orientation"],
                    "description": "IT equipment not ready before orientation day",
                },
            ],
        },
        {
            "name": "Insurance Claims",
            "category": "insurance",
            "description": "Insurance claim processing from filing through settlement.",
            "expected_activities": [
                "Claim Filed",
                "Document Collection",
                "Assessment",
                "Approval",
                "Payment",
                "Close Claim",
            ],
            "kpis": [
                {
                    "name": "Claim Processing Time",
                    "metric": "avg_cycle_time",
                    "target": 240,
                    "unit": "hours",
                },
                {
                    "name": "Straight-Through Processing Rate",
                    "metric": "sla_compliance",
                    "target": 60,
                    "unit": "percent",
                },
            ],
            "anti_patterns": [
                {
                    "name": "Document Re-request",
                    "pattern": "repeated_activity",
                    "description": "Documents requested from claimant multiple times",
                },
                {
                    "name": "Payment Without Approval",
                    "pattern": "missing_activity",
                    "activity": "Approval",
                    "description": "Claim paid without formal approval step",
                },
            ],
        },
        {
            "name": "Patient Journey",
            "category": "healthcare",
            "description": "Patient journey through a healthcare facility from registration to follow-up.",
            "expected_activities": [
                "Registration",
                "Triage",
                "Examination",
                "Diagnosis",
                "Treatment",
                "Discharge",
                "Follow-up",
            ],
            "kpis": [
                {
                    "name": "Length of Stay",
                    "metric": "avg_cycle_time",
                    "target": 48,
                    "unit": "hours",
                },
                {
                    "name": "Readmission Rate",
                    "metric": "rework_rate",
                    "target": 10,
                    "unit": "percent",
                },
            ],
            "anti_patterns": [
                {
                    "name": "Skipped Triage",
                    "pattern": "missing_activity",
                    "activity": "Triage",
                    "description": "Patient examined without triage assessment",
                },
                {
                    "name": "Treatment Before Diagnosis",
                    "pattern": "wrong_order",
                    "activities": ["Treatment", "Diagnosis"],
                    "description": "Treatment started before formal diagnosis",
                },
            ],
        },
        # ── Additional industry templates (Tier 1.9 expansion) ────────
        {
            "name": "Loan Origination",
            "category": "banking",
            "description": "End-to-end retail loan origination from application through funding.",
            "expected_activities": [
                "Application Received", "KYC Check", "Credit Check",
                "Underwriting", "Decision", "Offer Sent", "Offer Accepted",
                "Documentation", "Funding",
            ],
            "kpis": [
                {"name": "Application-to-Funding Cycle Time", "metric": "avg_cycle_time", "target": 120, "unit": "hours"},
                {"name": "Decision Rate", "metric": "conformance_rate", "target": 95, "unit": "percent"},
            ],
            "anti_patterns": [
                {"name": "Skipped KYC", "pattern": "missing_activity", "activity": "KYC Check",
                 "description": "Funding proceeded without a KYC check — regulatory risk."},
                {"name": "Multiple Underwriting Rounds", "pattern": "repeated_activity",
                 "description": "Underwriting touched more than twice — inefficient."},
            ],
        },
        {
            "name": "Expense Approval",
            "category": "finance",
            "description": "Employee expense claim submission through reimbursement.",
            "expected_activities": [
                "Submit Expense", "Manager Review", "Finance Review",
                "Approve", "Reimburse",
            ],
            "kpis": [
                {"name": "Claim-to-Reimbursement Cycle", "metric": "avg_cycle_time", "target": 72, "unit": "hours"},
            ],
            "anti_patterns": [
                {"name": "Expense Over Limit", "pattern": "attribute_threshold",
                 "description": "Expense amount exceeds policy without escalation."},
            ],
        },
        {
            "name": "HR Onboarding",
            "category": "hr",
            "description": "New hire onboarding from offer accepted through day-one readiness.",
            "expected_activities": [
                "Offer Accepted", "Background Check", "Provisioning Requested",
                "Access Granted", "Equipment Shipped", "Orientation Scheduled", "Day One",
            ],
            "kpis": [
                {"name": "Time to Day One", "metric": "avg_cycle_time", "target": 240, "unit": "hours"},
            ],
            "anti_patterns": [
                {"name": "Late Access Grant", "pattern": "sla_violation",
                 "description": "Access not granted before Day One."},
            ],
        },
        {
            "name": "IT Incident Management (ITIL)",
            "category": "itsm",
            "description": "Classic ITIL incident lifecycle.",
            "expected_activities": [
                "Log Incident", "Categorize", "Prioritize", "Diagnose",
                "Resolve", "Close",
            ],
            "kpis": [
                {"name": "Mean Time to Resolve", "metric": "avg_cycle_time", "target": 8, "unit": "hours"},
                {"name": "First Call Resolution", "metric": "sla_compliance", "target": 70, "unit": "percent"},
            ],
            "anti_patterns": [
                {"name": "Reopened Incidents", "pattern": "repeated_activity",
                 "description": "Incident reopened after initial close."},
            ],
        },
        {
            "name": "Return Material Authorization (RMA)",
            "category": "supply_chain",
            "description": "Product return, inspection, and refund / replacement.",
            "expected_activities": [
                "RMA Requested", "RMA Approved", "Return Shipped",
                "Received", "Inspected", "Refund Issued",
            ],
            "kpis": [
                {"name": "Return-to-Refund Cycle", "metric": "avg_cycle_time", "target": 168, "unit": "hours"},
            ],
            "anti_patterns": [
                {"name": "Refund Without Inspection", "pattern": "wrong_order",
                 "activities": ["Refund Issued", "Inspected"]},
            ],
        },
        {
            "name": "Sales Opportunity (CRM)",
            "category": "sales",
            "description": "Lead → qualified → proposal → negotiation → closed-won/lost.",
            "expected_activities": [
                "Lead Captured", "Qualified", "Proposal Sent",
                "Negotiation", "Contract Signed", "Closed Won",
            ],
            "kpis": [
                {"name": "Sales Cycle", "metric": "avg_cycle_time", "target": 720, "unit": "hours"},
                {"name": "Win Rate", "metric": "sla_compliance", "target": 25, "unit": "percent"},
            ],
            "anti_patterns": [
                {"name": "Stalled Pipeline", "pattern": "long_wait_time",
                 "description": "Opportunity stuck in Negotiation > 14 days."},
            ],
        },
        {
            "name": "Customer Support Ticket",
            "category": "service",
            "description": "Support ticket from creation through resolution and CSAT.",
            "expected_activities": [
                "Ticket Created", "Assigned", "In Progress",
                "Escalated", "Resolved", "Closed",
            ],
            "kpis": [
                {"name": "First Response Time", "metric": "avg_cycle_time", "target": 1, "unit": "hours"},
                {"name": "Resolution Time", "metric": "avg_cycle_time", "target": 24, "unit": "hours"},
            ],
            "anti_patterns": [
                {"name": "Escalation Loop", "pattern": "repeated_activity", "description": "Ticket escalated more than twice."},
            ],
        },
        {
            "name": "Insurance Claims (Auto)",
            "category": "insurance",
            "description": "Auto insurance claim from first notice of loss through payout.",
            "expected_activities": [
                "FNOL Received", "Assigned Adjuster", "Inspection",
                "Coverage Verified", "Estimate", "Approval", "Payment",
            ],
            "kpis": [
                {"name": "FNOL-to-Payment", "metric": "avg_cycle_time", "target": 336, "unit": "hours"},
                {"name": "Cycle-Time Compliance", "metric": "sla_compliance", "target": 90, "unit": "percent"},
            ],
            "anti_patterns": [
                {"name": "Payment Before Coverage Verification", "pattern": "wrong_order",
                 "activities": ["Payment", "Coverage Verified"]},
            ],
        },
        {
            "name": "Mortgage Processing",
            "category": "banking",
            "description": "Mortgage application through closing and disbursement.",
            "expected_activities": [
                "Application", "Document Collection", "Appraisal",
                "Underwriting", "Conditional Approval", "Closing", "Disbursement",
            ],
            "kpis": [
                {"name": "Application-to-Closing", "metric": "avg_cycle_time", "target": 1080, "unit": "hours"},
            ],
            "anti_patterns": [
                {"name": "Missing Appraisal", "pattern": "missing_activity", "activity": "Appraisal"},
            ],
        },
        {
            "name": "Clinical Trial Enrollment",
            "category": "healthcare",
            "description": "Patient enrollment into a clinical trial with consent workflow.",
            "expected_activities": [
                "Screening", "Consent Obtained", "Eligibility Verified",
                "Randomized", "First Visit",
            ],
            "kpis": [
                {"name": "Screening-to-Randomization", "metric": "avg_cycle_time", "target": 168, "unit": "hours"},
            ],
            "anti_patterns": [
                {"name": "Randomization Without Consent", "pattern": "wrong_order",
                 "activities": ["Randomized", "Consent Obtained"]},
            ],
        },
        # ── E-Commerce content pack ───────────────────────────────────────────
        {
            "name": "E-Commerce Order-to-Fulfillment",
            "category": "ecommerce",
            "description": "End-to-end order lifecycle from payment capture through last-mile delivery. Covers pick, pack, ship, and delivery milestones. Pairs with the ecommerce_order_fulfillment recipe for multi-table ETL.",
            "expected_activities": [
                "Order Paid",
                "Pick Started",
                "Pack Completed",
                "Shipped",
                "Delivered",
            ],
            "kpis": [
                {
                    "name": "Order Cycle Time (Paid to Delivered)",
                    "metric": "avg_cycle_time",
                    "target": 96,
                    "unit": "hours",
                },
                {
                    "name": "OTIF Compliance",
                    "metric": "sla_compliance",
                    "target": 95,
                    "unit": "percent",
                },
                {
                    "name": "Rework / Re-pick Rate",
                    "metric": "rework_rate",
                    "target": 3,
                    "unit": "percent",
                },
            ],
            "anti_patterns": [
                {
                    "name": "Shipped Without Pack",
                    "pattern": "missing_activity",
                    "activity": "Pack Completed",
                    "description": "Order marked shipped before pack step was recorded — possible WMS data gap or process bypass.",
                },
                {
                    "name": "Stuck Order — No Ship After 4 Days",
                    "pattern": "long_wait_time",
                    "description": "More than 96 hours elapsed between Order Paid and Shipped without delivery.",
                },
                {
                    "name": "Re-pick Loop",
                    "pattern": "repeated_activity",
                    "description": "Pick Started appears more than once per order — indicates pick error or split fulfillment without separate case.",
                },
            ],
        },
        {
            "name": "E-Commerce Returns & Reverse Logistics",
            "category": "ecommerce",
            "description": "Reverse supply chain from return request through refund or restock. Surfaces return-to-refund cycle time, re-inspection rework, and refund-without-inspection control violations. Pairs with the ecommerce_returns_reverse_logistics recipe.",
            "expected_activities": [
                "Return Requested",
                "Return Approved",
                "Item Received",
                "Inspection Completed",
                "Restocked",
                "Refund Issued",
            ],
            "kpis": [
                {
                    "name": "Return-to-Refund Cycle Time",
                    "metric": "avg_cycle_time",
                    "target": 168,
                    "unit": "hours",
                },
                {
                    "name": "Rework Rate (Re-inspections)",
                    "metric": "rework_rate",
                    "target": 5,
                    "unit": "percent",
                },
                {
                    "name": "Process Conformance",
                    "metric": "conformance_fitness",
                    "target": 0.90,
                    "unit": "ratio",
                },
            ],
            "anti_patterns": [
                {
                    "name": "Refund Without Inspection",
                    "pattern": "wrong_order",
                    "activities": ["Refund Issued", "Inspection Completed"],
                    "description": "Refund issued before the returned item was inspected — financial control bypass.",
                },
                {
                    "name": "Unapproved Return Received",
                    "pattern": "wrong_order",
                    "activities": ["Item Received", "Return Approved"],
                    "description": "Item received in warehouse before the return request was formally approved.",
                },
                {
                    "name": "Re-inspection Loop",
                    "pattern": "repeated_activity",
                    "description": "Inspection Completed appears more than once — item failed quality check and was re-inspected.",
                },
            ],
        },
        {
            "name": "E-Commerce Subscription Dunning",
            "category": "ecommerce",
            "description": "Payment recovery lifecycle for failed subscription charges. Tracks invoice failure through retry cadence to recovery or cancellation. Pairs with the ecommerce_subscription_dunning recipe.",
            "expected_activities": [
                "Invoice Generated",
                "Payment Failed",
                "Retry Attempted",
                "Payment Recovered",
                "Subscription Cancelled",
            ],
            "kpis": [
                {
                    "name": "Dunning Cycle Time",
                    "metric": "avg_cycle_time",
                    "target": 168,
                    "unit": "hours",
                },
                {
                    "name": "Retry Rework Rate",
                    "metric": "rework_rate",
                    "target": 60,
                    "unit": "percent",
                },
            ],
            "anti_patterns": [
                {
                    "name": "Cancelled Without Retry",
                    "pattern": "missing_activity",
                    "activity": "Retry Attempted",
                    "description": "Subscription cancelled after first payment failure without any retry attempt — potential revenue loss.",
                },
                {
                    "name": "Excessive Retry Depth",
                    "pattern": "repeated_activity",
                    "description": "More than three retry attempts before resolution — billing system may be retrying on a blocked card.",
                },
            ],
        },
        # ── Logistics content pack ────────────────────────────────────────────
        {
            "name": "Logistics P2P Three-Way Match",
            "category": "logistics",
            "description": "Purchase Order / Goods Receipt / Invoice matching for logistics procurement spend. Surfaces three-way-match exceptions (invoice before GR, price variance), P2P cycle time, and payment cycle. Pairs with the logistics_p2p_three_way_match recipe.",
            "expected_activities": [
                "PO Created",
                "Goods Receipt Posted",
                "Invoice Received",
                "Three-Way Match Completed",
                "Payment Released",
            ],
            "kpis": [
                {
                    "name": "P2P Cycle Time (PO to Payment)",
                    "metric": "avg_cycle_time",
                    "target": 336,
                    "unit": "hours",
                },
                {
                    "name": "Three-Way Match Conformance",
                    "metric": "conformance_fitness",
                    "target": 0.92,
                    "unit": "ratio",
                },
                {
                    "name": "Rework Rate (Re-matching / Disputes)",
                    "metric": "rework_rate",
                    "target": 5,
                    "unit": "percent",
                },
            ],
            "anti_patterns": [
                {
                    "name": "Invoice Before Goods Receipt",
                    "pattern": "wrong_order",
                    "activities": ["Invoice Received", "Goods Receipt Posted"],
                    "description": "Invoice arrived before goods were received — three-way-match exception and potential fraud indicator.",
                },
                {
                    "name": "Payment Without Match",
                    "pattern": "wrong_order",
                    "activities": ["Payment Released", "Three-Way Match Completed"],
                    "description": "Payment released before the three-way match was completed — financial control bypass.",
                },
                {
                    "name": "Re-match Loop",
                    "pattern": "repeated_activity",
                    "description": "Three-Way Match Completed appears more than once — invoice was disputed and re-matched after correction.",
                },
                {
                    "name": "Missing Goods Receipt",
                    "pattern": "missing_activity",
                    "activity": "Goods Receipt Posted",
                    "description": "PO reached payment without a goods receipt — GR-less PO or missing data.",
                },
            ],
        },
        {
            "name": "Logistics OTIF Root-Cause Analysis",
            "category": "logistics",
            "description": "Identifies where OTIF failures originate across the shipment lifecycle. Tags each late case's first deviation — carrier tender rejection, origin dwell, transit delay, or last-mile failure. Slice by carrier, lane, and warehouse. Pairs with the logistics_otif_root_cause recipe.",
            "expected_activities": [
                "Order Released to Carrier",
                "Carrier Tendered",
                "Tender Accepted",
                "Picked Up",
                "In Transit",
                "Delivered",
            ],
            "kpis": [
                {
                    "name": "End-to-End Shipment Cycle Time",
                    "metric": "avg_cycle_time",
                    "target": 72,
                    "unit": "hours",
                },
                {
                    "name": "OTIF Process Conformance",
                    "metric": "conformance_fitness",
                    "target": 0.92,
                    "unit": "ratio",
                },
                {
                    "name": "Tender Rework Rate",
                    "metric": "rework_rate",
                    "target": 8,
                    "unit": "percent",
                },
            ],
            "anti_patterns": [
                {
                    "name": "Tender Rejected — Re-tender Required",
                    "pattern": "repeated_activity",
                    "description": "Carrier Tendered appears more than once — first tender was rejected and shipment had to be re-tendered to another carrier.",
                },
                {
                    "name": "Pickup Before Tender Acceptance",
                    "pattern": "wrong_order",
                    "activities": ["Picked Up", "Tender Accepted"],
                    "description": "Carrier picked up shipment before tender acceptance was recorded — data gap or out-of-sequence event.",
                },
                {
                    "name": "Missing Pickup Scan",
                    "pattern": "missing_activity",
                    "activity": "Picked Up",
                    "description": "Shipment moved directly from Released to Delivered with no pickup scan — tracking data gap.",
                },
                {
                    "name": "Long Origin Dwell",
                    "pattern": "long_wait_time",
                    "description": "More than 24 hours elapsed between Tender Accepted and Picked Up — origin dwell is the top OTIF failure cause.",
                },
            ],
        },
        {
            "name": "Logistics Carrier Performance Scorecard",
            "category": "logistics",
            "description": "Measures carrier SLA adherence across tender acceptance, on-time pickup, on-time delivery, and POD confirmation. Use case attributes (carrier_id, lane_id, service_level) as slice dimensions. Pairs with the logistics_carrier_scorecard recipe.",
            "expected_activities": [
                "Shipment Created",
                "Tender Sent",
                "Tender Accepted",
                "Picked Up",
                "Delivered",
                "Proof of Delivery Confirmed",
            ],
            "kpis": [
                {
                    "name": "End-to-End Carrier Cycle Time",
                    "metric": "avg_cycle_time",
                    "target": 48,
                    "unit": "hours",
                },
                {
                    "name": "Carrier SLA Conformance",
                    "metric": "conformance_fitness",
                    "target": 0.95,
                    "unit": "ratio",
                },
                {
                    "name": "Tender Rework Rate",
                    "metric": "rework_rate",
                    "target": 5,
                    "unit": "percent",
                },
            ],
            "anti_patterns": [
                {
                    "name": "SLA Breach — Delivery After Commitment Date",
                    "pattern": "sla_violation",
                    "description": "Delivered timestamp falls after committed_delivery_date — direct SLA breach.",
                },
                {
                    "name": "Tender Accepted But Never Picked Up",
                    "pattern": "missing_activity",
                    "activity": "Picked Up",
                    "description": "Carrier accepted tender but no pickup scan recorded — ghost acceptance or equipment failure.",
                },
                {
                    "name": "Missing POD",
                    "pattern": "missing_activity",
                    "activity": "Proof of Delivery Confirmed",
                    "description": "Shipment marked Delivered but no POD recorded — payment / dispute risk.",
                },
                {
                    "name": "Delivery Before Pickup",
                    "pattern": "wrong_order",
                    "activities": ["Delivered", "Picked Up"],
                    "description": "Delivery scan precedes pickup scan — out-of-sequence carrier event, data quality issue.",
                },
            ],
        },
    ]

    created_count = 0
    skipped_count = 0

    for tmpl_data in builtin_templates:
        # Check if template already exists by name
        existing = await db.execute(
            select(ProcessTemplate).where(ProcessTemplate.name == tmpl_data["name"])
        )
        if existing.scalar_one_or_none() is not None:
            skipped_count += 1
            continue

        template = ProcessTemplate(
            name=tmpl_data["name"],
            category=tmpl_data["category"],
            description=tmpl_data.get("description"),
            reference_model=tmpl_data.get("reference_model", {}),
            expected_activities=tmpl_data["expected_activities"],
            kpis=tmpl_data["kpis"],
            anti_patterns=tmpl_data["anti_patterns"],
            is_builtin=True,
        )
        db.add(template)
        created_count += 1

    await db.commit()

    return {
        "detail": "Template seeding complete",
        "created": created_count,
        "skipped": skipped_count,
        "total": len(builtin_templates),
    }


class InstallFromUrlRequest(BaseModel):
    url: str = Field(..., description="HTTPS URL to a JSON manifest")


_MANIFEST_MAX_BYTES = 1024 * 1024
_MANIFEST_MAX_REDIRECTS = 3


class _ManifestFetchError(Exception):
    """A manifest fetch failed. ``detail`` is safe to show the user."""

    def __init__(self, status_code: int, detail: str):
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail


async def _fetch_manifest(url: str) -> bytes:
    """GET ``url`` and return at most ``_MANIFEST_MAX_BYTES`` of body.

    Every hop, redirects included, must be a public https URL: the URL guard
    checks it before the request, and the client connects only to the address
    the guard approved. Redirects are followed by hand, at most
    ``_MANIFEST_MAX_REDIRECTS`` of them.
    """
    from app.services.infra.url_guard import (
        UnsafeUrlError,
        public_async_client,
        validate_public_url,
    )

    current = url.strip()
    async with public_async_client(timeout=30) as client:
        for _ in range(_MANIFEST_MAX_REDIRECTS + 1):
            try:
                await asyncio.to_thread(validate_public_url, current, allow_schemes={"https"})
                async with client.stream("GET", current) as resp:
                    if resp.is_redirect:
                        current = str(resp.url.join(resp.headers.get("location", "")))
                        continue
                    if resp.status_code >= 400:
                        raise _ManifestFetchError(
                            502, f"The manifest server answered with status {resp.status_code}."
                        )
                    body = bytearray()
                    async for chunk in resp.aiter_bytes():
                        body.extend(chunk)
                        if len(body) > _MANIFEST_MAX_BYTES:
                            raise _ManifestFetchError(400, "The manifest is larger than 1 MB.")
                    return bytes(body)
            except UnsafeUrlError as e:
                logger.warning("Template install refused %s: %s", current, e)
                raise _ManifestFetchError(
                    400, "The manifest URL and every redirect must be a public https address."
                ) from None
            except _ManifestFetchError:
                raise
            except Exception as e:  # network errors, TLS failures, timeouts
                logger.warning("Template install could not fetch %s: %s", current, e)
                raise _ManifestFetchError(502, "Could not fetch the manifest.") from None
    raise _ManifestFetchError(502, "The manifest URL redirected too many times.")


@router.post("/install-from-url", status_code=status.HTTP_201_CREATED)
async def install_template_from_url(
    body: InstallFromUrlRequest,
    db: AsyncSession = Depends(get_db),
    _admin: User = Depends(require_admin),
):
    """Fetch a process-template manifest from an HTTPS URL and install
    it into the local library.

    This is the lightweight "marketplace" flow — a distributed,
    GitHub-backed marketplace instead of a centralized one. The manifest
    must be a JSON document with the same shape as the builtin_templates
    entries: {name, category, description, expected_activities, kpis,
    anti_patterns}. The URL and every redirect must be a public https
    address, and errors don't repeat what the remote server sent.
    """
    import json

    if not body.url.strip().lower().startswith("https://"):
        raise HTTPException(status_code=400, detail="Only https:// URLs are allowed")

    try:
        raw = await _fetch_manifest(body.url)
    except _ManifestFetchError as e:
        raise HTTPException(status_code=e.status_code, detail=e.detail) from None

    try:
        manifest = json.loads(raw)
    except ValueError:
        raise HTTPException(status_code=400, detail="Manifest is not valid JSON")

    # Accept either a single template object or a list
    entries = manifest if isinstance(manifest, list) else [manifest]

    created = 0
    for entry in entries:
        name = entry.get("name") if isinstance(entry, dict) else None
        if not name or not isinstance(name, str):
            continue
        existing = await db.execute(select(ProcessTemplate).where(ProcessTemplate.name == name))
        if existing.scalar_one_or_none():
            continue
        template = ProcessTemplate(
            name=name,
            category=entry.get("category", "community"),
            description=entry.get("description"),
            reference_model=entry.get("reference_model", {}),
            expected_activities=entry.get("expected_activities", []),
            kpis=entry.get("kpis", []),
            anti_patterns=entry.get("anti_patterns", []),
            is_builtin=False,
        )
        db.add(template)
        created += 1

    await db.commit()
    return {"installed": created, "skipped": len(entries) - created, "url": body.url}
