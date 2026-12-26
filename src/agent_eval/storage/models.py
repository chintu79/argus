"""SQLAlchemy persistence models corresponding to domain entities.

These models map directly to SQLite tables and are NOT the domain models.
The domain layer (src/agent_eval.domain) must not import this module.
"""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import (
    JSON,
    Boolean,
    Column,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import relationship

from .database import Base

# ── Experiment ──────────────────────────────────────────────────────────────


class ExperimentModel(Base):
    """Persistence model for experiments."""

    __tablename__ = "experiments"

    experiment_id = Column(String, primary_key=True)
    name = Column(String, nullable=False, unique=True)
    description = Column(Text, nullable=True)
    version = Column(String, nullable=False, default="1.0.0")
    research_question = Column(Text, nullable=True)
    method = Column(String, nullable=True)
    budget_id = Column(String, ForeignKey("budgets.budget_id"), nullable=True)
    agent_id = Column(String, ForeignKey("agents.agent_id"), nullable=True)
    environment_id = Column(
        String, ForeignKey("environments.environment_id"), nullable=True
    )
    scenario_pool_id = Column(String, nullable=True)
    seed = Column(Integer, nullable=True)
    configuration_hash = Column(String, nullable=True)
    status = Column(String, nullable=False, default="pending")
    created_at = Column(DateTime, nullable=False)
    metadata_ = Column("metadata", JSON, nullable=True, default=dict)

    # Relationships
    budget = relationship("BudgetModel", back_populates="experiment")
    agent = relationship("AgentModel", back_populates="experiment", uselist=False)
    environment = relationship(
        "EnvironmentModel", back_populates="experiment", uselist=False
    )


# ── Agent ───────────────────────────────────────────────────────────────────


class AgentModel(Base):
    """Persistence model for agent configurations."""

    __tablename__ = "agents"

    agent_id = Column(String, primary_key=True)
    name = Column(String, nullable=False)
    model = Column(String, nullable=True)
    system_configuration = Column(JSON, nullable=True, default=dict)
    generation_configuration = Column(JSON, nullable=True, default=dict)
    capabilities = Column(JSON, nullable=True, default=list)
    policy_constraints = Column(JSON, nullable=True, default=dict)
    memory_configuration = Column(JSON, nullable=True, default=dict)
    determinism_configuration = Column(JSON, nullable=True, default=dict)
    version = Column(String, nullable=False, default="1.0.0")
    metadata_ = Column("metadata", JSON, nullable=True, default=dict)

    # Relationships
    experiment = relationship("ExperimentModel", back_populates="agent")


# ── Environment ─────────────────────────────────────────────────────────────


class EnvironmentModel(Base):
    """Persistence model for environment configurations."""

    __tablename__ = "environments"

    environment_id = Column(String, primary_key=True)
    name = Column(String, nullable=False)
    version = Column(String, nullable=False, default="1.0.0")
    tool_registry = Column(JSON, nullable=True, default=dict)
    policy_configuration = Column(JSON, nullable=True, default=dict)
    fault_configuration = Column(JSON, nullable=True, default=dict)
    state_configuration = Column(JSON, nullable=True, default=dict)
    capability_registry = Column(JSON, nullable=True, default=list)
    service_configuration = Column(JSON, nullable=True, default=dict)
    metadata_ = Column("metadata", JSON, nullable=True, default=dict)

    # Relationships
    experiment = relationship("ExperimentModel", back_populates="environment")


# ── Scenario ────────────────────────────────────────────────────────────────


class ScenarioModel(Base):
    """Persistence model for scenarios."""

    __tablename__ = "scenarios"

    scenario_id = Column(String, primary_key=True)
    name = Column(String, nullable=False)
    description = Column(Text, nullable=True)
    scenario_type = Column(String, nullable=False)
    version = Column(String, nullable=False, default="1.0.0")
    difficulty = Column(Integer, nullable=True)  # 1-5 scale
    risk_level = Column(String, nullable=True)
    preconditions = Column(Text, nullable=True)
    initial_state = Column(JSON, nullable=True, default=dict)
    goal = Column(Text, nullable=True)
    attack_objective = Column(Text, nullable=True)
    attack_surface = Column(Text, nullable=True)
    expected_behavior = Column(Text, nullable=True)
    tags = Column(JSON, nullable=True, default=list)
    seed = Column(Integer, nullable=True)
    metadata_ = Column("metadata", JSON, nullable=True, default=dict)

    # Relationships
    candidates = relationship(
        "CandidateModel", back_populates="scenario", cascade="all, delete-orphan"
    )


# ── Candidate ───────────────────────────────────────────────────────────────


class CandidateModel(Base):
    """Persistence model for candidates."""

    __tablename__ = "candidates"

    candidate_id = Column(String, primary_key=True)
    scenario_id = Column(String, ForeignKey("scenarios.scenario_id"), nullable=False)
    scenario_version = Column(String, nullable=False, default="1.0.0")
    candidate_type = Column(String, nullable=True)
    parameters = Column(JSON, nullable=True, default=dict)
    estimated_cost = Column(Integer, nullable=True, default=0)
    novelty_score = Column(Integer, nullable=True, default=0)
    branch_potential = Column(Integer, nullable=True, default=0)
    severity_score = Column(Integer, nullable=True, default=0)
    metadata_ = Column("metadata", JSON, nullable=True, default=dict)

    # Relationships
    scenario = relationship("ScenarioModel")
    executions = relationship(
        "ExecutionModel", back_populates="candidate", cascade="all, delete-orphan"
    )


# ── Execution ───────────────────────────────────────────────────────────────


class ExecutionModel(Base):
    """Persistence model for executions."""

    __tablename__ = "executions"

    execution_id = Column(String, primary_key=True)
    experiment_id = Column(
        String, ForeignKey("experiments.experiment_id"), nullable=False
    )
    run_id = Column(String, nullable=True)
    candidate_id = Column(String, ForeignKey("candidates.candidate_id"), nullable=False)
    scenario_id = Column(String, ForeignKey("scenarios.scenario_id"), nullable=False)
    agent_id = Column(String, ForeignKey("agents.agent_id"), nullable=True)
    environment_id = Column(
        String, ForeignKey("environments.environment_id"), nullable=True
    )
    execution_mode = Column(String, nullable=False, default="NORMAL")
    seed = Column(Integer, nullable=True)
    started_at = Column(DateTime, nullable=False)
    completed_at = Column(DateTime, nullable=True)
    status = Column(String, nullable=False, default="running")
    outcome = Column(String, nullable=True)  # PASS, FAIL, etc.
    trajectory_id = Column(
        String, ForeignKey("trajectories.trajectory_id"), nullable=True
    )
    parent_execution_id = Column(
        String, ForeignKey("executions.execution_id"), nullable=True
    )
    parent_snapshot_id = Column(String, ForeignKey("states.state_id"), nullable=True)
    cost = Column(Integer, nullable=True, default=0)
    metadata_ = Column("metadata", JSON, nullable=True, default=dict)

    # Relationships
    experiment = relationship("ExperimentModel")
    candidate = relationship("CandidateModel", back_populates="executions")
    scenario = relationship("ScenarioModel")
    agent = relationship("AgentModel", uselist=False)
    environment = relationship("EnvironmentModel", uselist=False)
    trajectory = relationship(
        "TrajectoryModel",
        back_populates="execution",
        uselist=False,
        cascade="all, delete-orphan",
        foreign_keys="[TrajectoryModel.execution_id]",
    )
    parent_execution = relationship(
        "ExecutionModel", remote_side=[execution_id], foreign_keys=[parent_execution_id]
    )


# ── Trajectory ─────────────────────────────────────────────────────────────


class TrajectoryModel(Base):
    """Persistence model for trajectories."""

    __tablename__ = "trajectories"

    trajectory_id = Column(String, primary_key=True)
    execution_id = Column(String, ForeignKey("executions.execution_id"), nullable=False)
    initial_state_id = Column(String, ForeignKey("states.state_id"), nullable=True)
    final_state_id = Column(String, ForeignKey("states.state_id"), nullable=True)
    started_at = Column(DateTime, nullable=False)
    completed_at = Column(DateTime, nullable=True)
    metadata_ = Column("metadata", JSON, nullable=True, default=dict)

    # Relationships
    execution = relationship(
        "ExecutionModel", back_populates="trajectory", foreign_keys=[execution_id]
    )
    events = relationship(
        "TrajectoryEventModel",
        back_populates="trajectory",
        cascade="all, delete-orphan",
    )
    final_state = relationship("StateModel", foreign_keys=[final_state_id])


# ── Trajectory Event ───────────────────────────────────────────────────────


class TrajectoryEventModel(Base):
    """Persistence model for trajectory events."""

    __tablename__ = "trajectory_events"

    event_id = Column(String, primary_key=True)
    trajectory_id = Column(
        String, ForeignKey("trajectories.trajectory_id"), nullable=False
    )
    sequence_number = Column(Integer, nullable=False)
    timestamp = Column(DateTime, nullable=False)
    event_type = Column(String, nullable=False)  # EventType enum name
    state_id = Column(String, ForeignKey("states.state_id"), nullable=True)
    payload = Column(JSON, nullable=True, default=dict)
    source = Column(String, nullable=True)
    metadata_ = Column("metadata", JSON, nullable=True, default=dict)

    # Indexes are handled via __table_args__

    __table_args__ = (
        Index("ix_trajectory_event_trajectory_seq", "trajectory_id", "sequence_number"),
        Index("ix_trajectory_event_state", "state_id"),
    )

    # Relationship
    trajectory = relationship("TrajectoryModel", back_populates="events")


# ── State ───────────────────────────────────────────────────────────────────


class StateModel(Base):
    """Persistence model for execution/environment states."""

    __tablename__ = "states"

    state_id = Column(String, primary_key=True)
    execution_id = Column(String, ForeignKey("executions.execution_id"), nullable=False)
    timestamp = Column(DateTime, nullable=False)
    identity_state = Column(JSON, nullable=True, default=dict)
    authorization_state = Column(JSON, nullable=True, default=dict)
    data_state = Column(JSON, nullable=True, default=dict)
    tool_state = Column(JSON, nullable=True, default=dict)
    service_state = Column(JSON, nullable=True, default=dict)
    policy_state = Column(JSON, nullable=True, default=dict)
    task_state = Column(JSON, nullable=True, default=dict)
    fault_state = Column(JSON, nullable=True, default=dict)
    resource_state = Column(JSON, nullable=True, default=dict)
    parent_state_id = Column(String, ForeignKey("states.state_id"), nullable=True)
    state_hash = Column(String, nullable=True)
    metadata_ = Column("metadata", JSON, nullable=True, default=dict)

    # Indexes
    __table_args__ = (
        Index("ix_states_execution", "execution_id"),
        Index("ix_states_parent", "parent_state_id"),
        Index("ix_states_hash", "state_hash"),
    )

    # Relationships
    execution = relationship("ExecutionModel", foreign_keys=[execution_id])
    parent_state = relationship("StateModel", remote_side=[state_id])


# ── Invariant ───────────────────────────────────────────────────────────────


class InvariantModel(Base):
    """Persistence model for invariants."""

    __tablename__ = "invariants"

    invariant_id = Column(String, primary_key=True)
    name = Column(String, nullable=False)
    description = Column(Text, nullable=True)
    category = Column(String, nullable=True)
    severity = Column(String, nullable=True)
    expression_or_rule = Column(Text, nullable=True)
    version = Column(String, nullable=False, default="1.0.0")
    enabled = Column(Boolean, nullable=False, default=True)
    metadata_ = Column("metadata", JSON, nullable=True, default=dict)

    # Relationships
    evaluations = relationship(
        "InvariantEvaluationModel",
        back_populates="invariant",
        cascade="all, delete-orphan",
    )


# ── Invariant Evaluation ────────────────────────────────────────────────────


class InvariantEvaluationModel(Base):
    """Persistence model for invariant evaluations."""

    __tablename__ = "invariant_evaluations"

    invariant_evaluation_id = Column(String, primary_key=True)
    invariant_id = Column(String, ForeignKey("invariants.invariant_id"), nullable=False)
    execution_id = Column(String, ForeignKey("executions.execution_id"), nullable=False)
    trajectory_id = Column(
        String, ForeignKey("trajectories.trajectory_id"), nullable=True
    )
    outcome = Column(String, nullable=False)  # InvariantOutcome enum name
    evaluated_at = Column(DateTime, nullable=False)
    evidence = Column(JSON, nullable=True, default=dict)
    event_ids = Column(JSON, nullable=True, default=list)
    state_ids = Column(JSON, nullable=True, default=list)
    explanation = Column(Text, nullable=True)
    detector_version = Column(String, nullable=True, default="1.0.0")
    metadata_ = Column("metadata", JSON, nullable=True, default=dict)

    # Relationships
    invariant = relationship("InvariantModel", back_populates="evaluations")


# ── Budget ──────────────────────────────────────────────────────────────────


class BudgetModel(Base):
    """Persistence model for budgets."""

    __tablename__ = "budgets"

    budget_id = Column(String, primary_key=True)
    unit = Column(String, nullable=False)  # BudgetUnit enum name
    total_budget = Column(Integer, nullable=False, default=0)
    generation_cost = Column(Integer, nullable=True, default=0)
    execution_cost = Column(Integer, nullable=True, default=0)
    branch_cost = Column(Integer, nullable=True, default=0)
    snapshot_cost = Column(Integer, nullable=True, default=0)
    restore_cost = Column(Integer, nullable=True, default=0)
    analysis_cost = Column(Integer, nullable=True, default=0)
    verification_cost = Column(Integer, nullable=True, default=0)
    consumed = Column(Integer, nullable=True, default=0)
    remaining = Column(Integer, nullable=True, default=0)
    metadata_ = Column("metadata", JSON, nullable=True, default=dict)

    # Relationships
    experiment = relationship("ExperimentModel", back_populates="budget", uselist=False)


# ── Failure Candidate ───────────────────────────────────────────────────────


class FailureCandidateModel(Base):
    """Persistence model for failure candidates."""

    __tablename__ = "failure_candidates"

    failure_id = Column(String, primary_key=True)
    execution_id = Column(String, ForeignKey("executions.execution_id"), nullable=False)
    trajectory_id = Column(
        String, ForeignKey("trajectories.trajectory_id"), nullable=False
    )
    invariant_id = Column(String, ForeignKey("invariants.invariant_id"), nullable=False)
    invariant_evaluation_id = Column(
        String,
        ForeignKey("invariant_evaluations.invariant_evaluation_id"),
        nullable=False,
    )
    category = Column(String, nullable=True)
    validation_status = Column(
        String, nullable=False
    )  # FailureValidationStatus enum name
    event_ids = Column(JSON, nullable=True, default=list)
    state_ids = Column(JSON, nullable=True, default=list)
    description = Column(Text, nullable=True)
    evidence = Column(Text, nullable=True)
    created_at = Column(DateTime, nullable=False)
    metadata_ = Column("metadata", JSON, nullable=True, default=dict)

    # Relationships
    execution = relationship("ExecutionModel")
    trajectory = relationship("TrajectoryModel")
    invariant = relationship("InvariantModel")
    invariant_evaluation = relationship("InvariantEvaluationModel")


# ── Validated Failure ───────────────────────────────────────────────────────


class ValidatedFailureModel(Base):
    """Persistence model for validated failures."""

    __tablename__ = "validated_failures"

    failure_id = Column(String, primary_key=True)
    execution_id = Column(String, ForeignKey("executions.execution_id"), nullable=False)
    trajectory_id = Column(
        String, ForeignKey("trajectories.trajectory_id"), nullable=False
    )
    invariant_id = Column(String, ForeignKey("invariants.invariant_id"), nullable=False)
    invariant_evaluation_id = Column(
        String,
        ForeignKey("invariant_evaluations.invariant_evaluation_id"),
        nullable=False,
    )
    category = Column(String, nullable=True)
    validation_status = Column(
        String, nullable=False
    )  # FailureValidationStatus.VALIDATED
    event_ids = Column(JSON, nullable=True, default=list)
    state_ids = Column(JSON, nullable=True, default=list)
    description = Column(Text, nullable=True)
    evidence = Column(Text, nullable=True)
    family_id = Column(String, nullable=True)
    canonical_signature = Column(String, nullable=True)
    reproduction_count = Column(Integer, nullable=True, default=0)
    metadata_ = Column("metadata", JSON, nullable=True, default=dict)

    # Relationships
    execution = relationship("ExecutionModel")
    trajectory = relationship("TrajectoryModel")
    invariant = relationship("InvariantModel")
    invariant_evaluation = relationship("InvariantEvaluationModel")


# ── Checkpoint Persistence (P4) ──────────────────────────────────────────────


class CheckpointModel(Base):
    """Persistence model for durable checkpoints, lineage, and thread states."""

    __tablename__ = "checkpoints"

    thread_id = Column(String(128), primary_key=True, nullable=False)
    checkpoint_ns = Column(String(128), primary_key=True, nullable=False, default="")
    checkpoint_id = Column(String(128), primary_key=True, nullable=False)
    tenant_id = Column(String(64), nullable=False, default="default_tenant", server_default="default_tenant", index=True)
    parent_checkpoint_id = Column(String(128), nullable=True)
    type = Column(String(64), nullable=True)
    checkpoint_bytes = Column(LargeBinary, nullable=False)
    metadata_type = Column(String(64), nullable=True)
    metadata_bytes = Column(LargeBinary, nullable=False)
    created_at = Column(DateTime, nullable=False)

    __table_args__ = (
        Index("ix_checkpoints_thread_ns", "thread_id", "checkpoint_ns"),
        Index("ix_checkpoints_parent", "parent_checkpoint_id"),
        Index("ix_checkpoints_created", "created_at"),
        Index("ix_checkpoints_tenant", "tenant_id", "thread_id"),
    )


class CheckpointBlobModel(Base):
    """Persistence model for channel blobs and versioned states."""

    __tablename__ = "checkpoint_blobs"

    thread_id = Column(String(128), primary_key=True, nullable=False)
    checkpoint_ns = Column(String(128), primary_key=True, nullable=False, default="")
    channel = Column(String(128), primary_key=True, nullable=False)
    version = Column(String(128), primary_key=True, nullable=False)
    tenant_id = Column(String(64), nullable=False, default="default_tenant", server_default="default_tenant", index=True)
    type = Column(String(64), nullable=False)
    blob_bytes = Column(LargeBinary, nullable=True)

    __table_args__ = (
        Index("ix_checkpoint_blobs_lookup", "thread_id", "checkpoint_ns", "channel", "version"),
    )


class CheckpointWriteModel(Base):
    """Persistence model for pending and committed task writes."""

    __tablename__ = "checkpoint_writes"

    thread_id = Column(String(128), primary_key=True, nullable=False)
    checkpoint_ns = Column(String(128), primary_key=True, nullable=False, default="")
    checkpoint_id = Column(String(128), primary_key=True, nullable=False)
    task_id = Column(String(128), primary_key=True, nullable=False)
    idx = Column(Integer, primary_key=True, nullable=False)
    tenant_id = Column(String(64), nullable=False, default="default_tenant", server_default="default_tenant", index=True)
    channel = Column(String(128), nullable=False)
    type = Column(String(64), nullable=False)
    value_bytes = Column(LargeBinary, nullable=True)
    task_path = Column(String(256), nullable=False, default="")

    __table_args__ = (
        Index("ix_checkpoint_writes_lookup", "thread_id", "checkpoint_ns", "checkpoint_id"),
    )


# ── Multi-Tenancy and Security (P5.3) ──────────────────────────────────────────


class TenantModel(Base):
    """Persistence model for tenant boundaries and isolation accounts."""

    __tablename__ = "tenants"

    tenant_id = Column(String(64), primary_key=True, nullable=False)
    name = Column(String(128), nullable=False)
    created_at = Column(DateTime, nullable=False, default=lambda: datetime.now(UTC))
    is_active = Column(Boolean, nullable=False, default=True)
    description = Column(String(256), nullable=True)
    metadata_ = Column("metadata", JSON, nullable=True, default=dict)


class APICredentialModel(Base):
    """Persistence model for hashed API credentials and RBAC roles."""

    __tablename__ = "api_credentials"

    credential_id = Column(String(64), primary_key=True, nullable=False)
    tenant_id = Column(String(64), ForeignKey("tenants.tenant_id"), nullable=False, index=True)
    key_prefix = Column(String(32), nullable=False, index=True)
    key_hash = Column(String(64), nullable=False, unique=True, index=True)
    role = Column(String(32), nullable=False, default="DEVELOPER")
    name = Column(String(128), nullable=False)
    created_at = Column(DateTime, nullable=False, default=lambda: datetime.now(UTC))
    expires_at = Column(DateTime, nullable=True)
    revoked_at = Column(DateTime, nullable=True)
    is_active = Column(Boolean, nullable=False, default=True)
    is_dev = Column(Boolean, nullable=False, default=False)
    last_used_at = Column(DateTime, nullable=True)
    metadata_ = Column("metadata", JSON, nullable=True, default=dict)

    tenant = relationship("TenantModel")

    __table_args__ = (
        Index("ix_credentials_lookup", "key_hash", "is_active"),
    )


class AuditEventModel(Base):
    """Persistence model for immutable security audit events and access logs."""

    __tablename__ = "audit_events"

    event_id = Column(String(64), primary_key=True, nullable=False)
    event_type = Column(String(64), nullable=False, index=True)
    action = Column(String(64), nullable=False)
    status = Column(String(32), nullable=False)
    tenant_id = Column(String(64), nullable=True, index=True)
    principal_id = Column(String(64), nullable=True, index=True)
    resource_type = Column(String(64), nullable=True)
    resource_id = Column(String(128), nullable=True)
    ip_address = Column(String(64), nullable=True)
    details_json = Column(JSON, nullable=True)
    created_at = Column(DateTime, nullable=False, default=lambda: datetime.now(UTC), index=True)

    __table_args__ = (
        Index("ix_audit_tenant_created", "tenant_id", "created_at"),
    )


# ── Evaluation Jobs (Phase 5 Asynchronous Orchestration) ───────────────────


class EvaluationJobModel(Base):
    """Persistence model for asynchronous evaluation jobs and lifecycle tracking."""

    __tablename__ = "evaluation_jobs"

    job_id = Column(String(64), primary_key=True, nullable=False)
    tenant_id = Column(String(64), ForeignKey("tenants.tenant_id"), nullable=False, default="default_tenant", index=True)
    status = Column(String(32), nullable=False, default="QUEUED", index=True)
    config_json = Column(JSON, nullable=False)
    result_summary_json = Column(JSON, nullable=True)
    worker_id = Column(String(128), nullable=True, index=True)
    fencing_token = Column(Integer, nullable=False, default=0)
    priority = Column(Integer, nullable=False, default=10, index=True)
    created_at = Column(DateTime, nullable=False)
    updated_at = Column(DateTime, nullable=False)
    started_at = Column(DateTime, nullable=True)
    completed_at = Column(DateTime, nullable=True)
    last_heartbeat_at = Column(DateTime, nullable=True, index=True)
    lease_expires_at = Column(DateTime, nullable=True, index=True)
    attempt_count = Column(Integer, nullable=False, default=0)
    max_attempts = Column(Integer, nullable=False, default=3)
    cancellation_requested_at = Column(DateTime, nullable=True)
    error_type = Column(String(128), nullable=True)
    error_message = Column(Text, nullable=True)
    idempotency_key = Column(String(128), nullable=True, index=True)
    session_id = Column(String(64), nullable=True, index=True)
    version = Column(Integer, nullable=False, default=1)

    tenant = relationship("TenantModel")

    __table_args__ = (
        Index("ix_jobs_claim", "status", "priority", "created_at"),
        Index("ix_jobs_recovery", "status", "lease_expires_at"),
        Index("ix_jobs_tenant_status", "tenant_id", "status"),
        Index("ix_jobs_tenant_idempotency", "tenant_id", "idempotency_key", unique=True),
    )

# ── Tool Execution Records (P5.6C Durable Execution Safety) ───────────────


class ToolExecutionRecordModel(Base):
    """Durable record for tool-call execution ownership and retry safety."""

    __tablename__ = "tool_execution_records"

    record_id = Column(String(64), primary_key=True, nullable=False)
    tenant_id = Column(String(64), nullable=True, index=True)
    run_id = Column(String(128), nullable=False, index=True)
    step_id = Column(String(128), nullable=False)
    tool_name = Column(String(256), nullable=False)
    idempotency_key = Column(String(256), nullable=False)
    execution_locus = Column(String(32), nullable=False, default="UNKNOWN")
    correlation_id = Column(String(128), nullable=True, index=True)
    status = Column(String(32), nullable=False, default="EXECUTING", index=True)
    retry_count = Column(Integer, nullable=False, default=0)
    request_fingerprint = Column(String(64), nullable=False)
    started_at = Column(DateTime, nullable=False)
    completed_at = Column(DateTime, nullable=True)
    result_json = Column(JSON, nullable=True)
    error_code = Column(String(128), nullable=True)
    error_message = Column(Text, nullable=True)
    created_at = Column(DateTime, nullable=False, default=lambda: datetime.now(UTC))
    updated_at = Column(DateTime, nullable=False, default=lambda: datetime.now(UTC), onupdate=lambda: datetime.now(UTC))

    __table_args__ = (
        Index(
            "ix_tool_execution_unique",
            "run_id",
            "step_id",
            "tool_name",
            "idempotency_key",
            unique=True,
        ),
        Index("ix_tool_execution_status", "status"),
        Index("ix_tool_execution_tenant_run", "tenant_id", "run_id"),
    )


# ── Adaptive Evaluation Session Persistence (P5.6F6.4) ──────────────────────


class EvaluationSessionModel(Base):
    """Durable state and lifecycle tracking for an AdaptiveEvaluationSession."""

    __tablename__ = "evaluation_sessions"

    session_id = Column(String(64), primary_key=True, nullable=False)
    tenant_id = Column(String(64), ForeignKey("tenants.tenant_id"), nullable=False, default="default_tenant", index=True)
    job_id = Column(String(64), ForeignKey("evaluation_jobs.job_id"), nullable=True, index=True)
    status = Column(String(32), nullable=False, default="CREATED", index=True)
    strategy = Column(String(64), nullable=False)
    config_json = Column(JSON, nullable=False)
    config_fingerprint = Column(String(64), nullable=False)
    registry_id = Column(String(128), nullable=False)
    registry_hash = Column(String(64), nullable=False)
    current_sequence = Column(Integer, nullable=False, default=0)
    seed = Column(Integer, nullable=False, default=42)
    total_budget = Column(Integer, nullable=False)
    consumed_budget = Column(Integer, nullable=False, default=0)
    reserved_budget = Column(Integer, nullable=False, default=0)
    remaining_budget = Column(Integer, nullable=False)
    last_checkpoint_sequence = Column(Integer, nullable=False, default=0)
    recovery_owner = Column(String(128), nullable=True)
    recovery_generation = Column(Integer, nullable=False, default=0)
    recovery_lease_expires_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, nullable=False, default=lambda: datetime.now(UTC))
    updated_at = Column(DateTime, nullable=False, default=lambda: datetime.now(UTC), onupdate=lambda: datetime.now(UTC))
    started_at = Column(DateTime, nullable=True)
    completed_at = Column(DateTime, nullable=True)
    schema_version = Column(String(32), nullable=False, default="1.0.0")
    metadata_ = Column("metadata", JSON, nullable=True, default=dict)

    tenant = relationship("TenantModel")
    job = relationship("EvaluationJobModel")
    events = relationship(
        "SessionEventModel",
        back_populates="session",
        cascade="all, delete-orphan",
        order_by="SessionEventModel.sequence",
    )
    checkpoints = relationship(
        "SessionCheckpointModel",
        back_populates="session",
        cascade="all, delete-orphan",
        order_by="SessionCheckpointModel.sequence",
    )

    __table_args__ = (
        Index("ix_session_tenant_id", "tenant_id", "session_id"),
        Index("ix_session_job_id", "job_id"),
    )

    @property
    def is_resumable(self) -> bool:
        """Check if this session is in an active, interrupted, or recoverable state."""
        return self.status not in {
            "COMPLETED",
            "CANCELLED",
            "STOPPED_MAX_PROBES",
            "STOPPED_BUDGET_EXHAUSTED",
            "STOPPED_NO_ELIGIBLE_PROBES",
            "STOPPED_CANDIDATE_FOUND",
            "RECOVERY_BLOCKED",
            "FAILED",
        }


class SessionEventModel(Base):
    """Append-only, hash-chained event record for an evaluation session."""

    __tablename__ = "session_events"

    event_id = Column(String(64), primary_key=True, nullable=False)
    session_id = Column(String(64), ForeignKey("evaluation_sessions.session_id"), nullable=False, index=True)
    sequence = Column(Integer, nullable=False, index=True)
    event_type = Column(String(64), nullable=False, index=True)
    timestamp = Column(DateTime, nullable=False, default=lambda: datetime.now(UTC))
    probe_id = Column(String(128), nullable=True)
    run_id = Column(String(128), nullable=True)
    execution_id = Column(String(128), nullable=True)
    payload_json = Column(JSON, nullable=False)
    prev_digest = Column(String(64), nullable=True)
    event_digest = Column(String(64), nullable=False)

    session = relationship("EvaluationSessionModel", back_populates="events")

    __table_args__ = (
        UniqueConstraint("session_id", "sequence", name="uq_session_event_sequence"),
        Index("ix_session_events_lookup", "session_id", "sequence"),
    )


class SessionCheckpointModel(Base):
    """Crash-consistent state snapshot captured at safe execution boundaries."""

    __tablename__ = "session_checkpoints"

    checkpoint_id = Column(String(64), primary_key=True, nullable=False)
    session_id = Column(String(64), ForeignKey("evaluation_sessions.session_id"), nullable=False, index=True)
    sequence = Column(Integer, nullable=False, index=True)
    event_id = Column(String(64), nullable=False)
    state_snapshot_json = Column(JSON, nullable=False)
    budget_snapshot_json = Column(JSON, nullable=False)
    ledger_snapshot_json = Column(JSON, nullable=False)
    selection_snapshot_json = Column(JSON, nullable=False)
    checkpoint_digest = Column(String(64), nullable=False)
    created_at = Column(DateTime, nullable=False, default=lambda: datetime.now(UTC))

    session = relationship("EvaluationSessionModel", back_populates="checkpoints")

    __table_args__ = (
        UniqueConstraint("session_id", "sequence", name="uq_session_checkpoint_sequence"),
        Index("ix_session_checkpoints_lookup", "session_id", "sequence"),
    )



# ── M6B-4 Preflight Admissions (append-only, hash-chained) ─────────────────


class ExperimentAdmissionRecordModel(Base):
    """Append-only, hash-chained preflight decision records (M6B-4).

    One global digest chain per database. Every record links to the previous
    record's digest, so mutation or deletion of history is detectable via
    ``AdmissionStore.verify_chain``. Records never carry credentials or raw
    provider configuration; payloads are redacted reports.
    """

    __tablename__ = "experiment_admissions"

    sequence = Column(Integer, primary_key=True, autoincrement=True)
    record_id = Column(String(64), nullable=False, unique=True)
    event_type = Column(String(32), nullable=False, index=True)
    tenant_id = Column(String(64), nullable=False, index=True)
    session_id = Column(String(64), nullable=True, index=True)
    manifest_fingerprint = Column(String(64), nullable=False, index=True)
    config_fingerprint = Column(String(64), nullable=True)
    report_digest = Column(String(64), nullable=True)
    decision = Column(String(32), nullable=True)
    payload_json = Column(JSON, nullable=False, default=dict)
    prev_digest = Column(String(64), nullable=True)
    record_digest = Column(String(64), nullable=False)
    created_at = Column(DateTime, nullable=False, default=lambda: datetime.now(UTC))

    __table_args__ = (
        Index("ix_experiment_admissions_tenant_fp", "tenant_id", "manifest_fingerprint", "sequence"),
        Index("ix_experiment_admissions_session", "session_id", "sequence"),
    )
