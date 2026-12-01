"""Process Gaussian HMM jobs in the thermal evidence worker."""
from core.errors import DomainError
from domain.decodes import calculate
from domain.model_versions import reevaluate_calculate


def run(conn,kind,payload):
    if kind=="decode_bath":
        return calculate(conn,payload["code"],payload.get("model_version_id"))
    if kind=="reevaluate_bath":
        return reevaluate_calculate(conn,payload["model_version_id"],payload["code"])
    raise DomainError(422,"Unknown bath-state decoding job")
