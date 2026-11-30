"""Process Gaussian HMM jobs in the thermal evidence worker."""
from core.errors import DomainError
from domain.decodes import calculate


def run(conn,kind,payload):
    if kind=="decode_bath":
        return calculate(conn,payload["code"])
    raise DomainError(422,"Unknown bath-state decoding job")
