class InvestError(Exception):
    pass


class ValidationError(InvestError):
    pass


class UnitMismatchError(ValidationError):
    pass


class CycleError(ValidationError):
    def __init__(self, path: tuple[str, ...]):
        self.path = path
        joined = " -> ".join(path)
        super().__init__(f"same-period cycle rejected: {joined}")


class ModelValidationError(ValidationError):
    pass


class EvidenceError(InvestError):
    pass
