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


class IdentityError(InvestError):
    pass


class AmbiguousIdentityError(IdentityError):
    def __init__(self, message: str, candidates: tuple[str, ...]):
        self.candidates = candidates
        joined = ", ".join(candidates)
        super().__init__(f"{message}: {joined}")


class ProviderError(InvestError):
    pass


class FxError(InvestError):
    pass
