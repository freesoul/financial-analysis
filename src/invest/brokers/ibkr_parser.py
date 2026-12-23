"""Offline parsing of Flex Web Service XML envelopes, not portfolio accounting."""

from dataclasses import dataclass, field
from xml.etree import ElementTree

from .errors import BrokerError


class FlexXmlError(BrokerError):
    """Malformed, unsafe or unrecognized Flex XML."""


@dataclass(frozen=True, repr=False)
class FlexEnvelope:
    """Private parsed payload; repr intentionally omits reference codes and accounts."""

    kind: str
    error_code: str | None = None
    reference_code: str | None = None
    statements: tuple = field(default_factory=tuple)

    def __repr__(self) -> str:
        return "<FlexEnvelope private>"


def parse_flex_xml(content: bytes) -> FlexEnvelope:
    """Classify an XML response, including broker errors returned with HTTP 200.

    This function does not certify report completeness or normalize positions. A
    successfully parsed envelope must not by itself replace any portfolio snapshot.
    """
    if b"\x00" in content or b"<!DOCTYPE" in content.upper() or b"<!ENTITY" in content.upper():
        raise FlexXmlError("Flex XML DTDs, entities and unsupported encodings are not accepted")
    try:
        root = ElementTree.fromstring(content)
    except (ElementTree.ParseError, ValueError, LookupError):
        raise FlexXmlError("Malformed Flex XML") from None
    if root.tag == "FlexStatementResponse":
        status = (root.findtext("Status") or "").strip().lower()
        if status == "fail":
            code = (root.findtext("ErrorCode") or "").strip()
            if not code.isdigit():
                raise FlexXmlError("Flex failure response has no numeric error code")
            return FlexEnvelope(kind="error", error_code=code)
        reference = (root.findtext("ReferenceCode") or "").strip()
        if status == "success" and reference.isdigit():
            return FlexEnvelope(kind="reference", reference_code=reference)
        raise FlexXmlError("Unrecognized Flex service response")
    if root.tag == "FlexQueryResponse":
        statements = root.find("FlexStatements")
        if statements is None:
            raise FlexXmlError("Flex report has no statements container")
        return FlexEnvelope(kind="report", statements=tuple(statements.findall("FlexStatement")))
    raise FlexXmlError("Unrecognized Flex XML root")
