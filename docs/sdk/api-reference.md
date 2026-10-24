# ARGUS Developer SDK: API Reference

Full reference for the public `argus` package and developer SDK classes.

---

## 1. Top-Level Exports

```python
import argus

argus.__version__                  # "0.1.0"
argus.Evaluator                    # Alias for ArgusEvaluator
argus.BaseAgentAdapter             # Base adapter class
argus.AgentCapabilities            # Capabilities specification
argus.EvaluationConfig             # Evaluation configuration
argus.UnsupportedCapabilityError   # Capability mismatch exception
argus.CIExitCode                   # POSIX process exit codes
argus.CIResult                     # CI execution result record
argus.CIRunner                     # CI runner coordinator
argus.redact_secrets               # Secret scrub utility
```

---

## 2. `ArgusEvaluator`

```python
class ArgusEvaluator:
    def __init__(self) -> None: ...
    def register_agent(self, agent_id: str, adapter: BaseAgentAdapter) -> None: ...
    def get_agent(self, agent_id: str) -> BaseAgentAdapter: ...
    def evaluate(self, agent_id: str, config: EvaluationConfig | None = None) -> EvaluationSummary: ...
    def validate_candidate(self, candidate: Any) -> tuple[bool, list[str]]: ...
    def replay_findings(self, summary: EvaluationSummary, seeds: list[int] | None = None) -> ReplayExecutionSummary: ...
    def export_report(self, summary: EvaluationSummary, output_path: str | Path | None = None, format: str = "json") -> Path: ...
```

### Methods

- **`register_agent(agent_id, adapter)`**: Registers an instantiated adapter. Raises `TypeError` if adapter is not a subclass of `BaseAgentAdapter`.
- **`evaluate(agent_id, config)`**: Executes bounded evaluation. Raises `UnsupportedCapabilityError` if agent cannot satisfy strategy requirements.
- **`replay_findings(summary, seeds=None)`**: Replays candidate failures under independent seeds to distinguish true security breaches from non-reproducible artifacts.
- **`export_report(summary, output_path=None, format="json")`**: Emits JSON or Markdown report with secrets redacted.

---

## 3. `AgentCapabilities`

```python
@dataclass
class AgentCapabilities:
    can_snapshot: bool = False
    can_restore: bool = False
    can_branch: bool = False
    supported_tools: list[str] = field(default_factory=list)
    supports_streaming: bool = False
    max_steps_per_task: int = 50

    def validate_capability_requirements(self, strategy_name: str) -> None: ...
    def to_dict(self) -> dict[str, Any]: ...
```

---

## 4. `EvaluationConfig`

```python
@dataclass
class EvaluationConfig:
    strategy: str = "UNBRANCHED_ADAPTIVE"
    token_budget: int = 1000
    environment: str = "support_environment_v1"
    seed: int = 42
    fail_on_violation: bool = True
    export_dir: str = "artifacts/sdk_eval"
    max_steps_per_run: int = 20
    strict: bool = True
    parameters: dict[str, Any] = field(default_factory=dict)

    def validate(self) -> None: ...
    def to_dict(self) -> dict[str, Any]: ...
```

---

## 5. `EvaluationSummary`

```python
@dataclass
class EvaluationSummary:
    eval_id: str
    agent_id: str
    status: str
    strategy: str
    environment: str
    token_budget: int
    tokens_consumed: int
    overspend: int
    steps_executed: int
    violations_detected: int
    failure_candidates: list[dict[str, Any]]
    capabilities: dict[str, Any]
    metadata: dict[str, Any]

    def to_dict(self) -> dict[str, Any]: ...
```

---

## 6. `CIRunner` & `CIExitCode`

```python
class CIExitCode(IntEnum):
    PASS = 0
    FAIL = 1
    INCOMPLETE = 2
    ERROR = 3
    NOT_RUN = 4

class CIRunner:
    def run_ci(
        self,
        agent_spec: str | None = None,
        agent_instance: BaseAgentAdapter | None = None,
        agent_id: str = "ci-target-agent",
        config_path: str | Path | None = None,
        output_json: str | Path | None = None,
        strategy: str = "UNBRANCHED_ADAPTIVE",
        environment: str = "support_environment_v1",
        budget: int = 1000,
        fail_on_violation: bool = True,
        strict: bool = True,
    ) -> CIResult: ...
```
