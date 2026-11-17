"""Tenant+user scoped raw artifact reads for 043 T106.

Returns only typed EvidenceRead values. No conversation, prompt or chain-of-thought
is accepted or returned.
"""
from __future__ import annotations

from collections.abc import Iterable, Mapping

from ...eval.investigation.review import ContentEvidenceResolver, EvidenceRead


class ScopedEvidenceReader:
    """Resolve raw tool artifacts with ownership and hash validation."""

    def __init__(self, resolver: ContentEvidenceResolver) -> None:
        self.resolver = resolver

    def read_artifacts(
        self,
        evidence_ids: Iterable[str],
        *,
        tenant_id: str,
        user_id: str,
    ) -> list[EvidenceRead]:
        reads: list[EvidenceRead] = []
        for evidence_id in dict.fromkeys(str(item) for item in evidence_ids):
            record = self.resolver.read_evidence(
                tenant_id=tenant_id,
                user_id=user_id,
                evidence_id=evidence_id,
            )
            if not isinstance(record, Mapping):
                continue
            if record.get("tenant_id") != tenant_id or record.get("user_id") != user_id:
                continue
            if record.get("evidence_id") != evidence_id or record.get("content") is None:
                continue
            artifact = record.get("artifact_ref")
            if not isinstance(artifact, Mapping):
                continue
            digest = record.get("artifact_sha256")
            if digest is not None and str(digest).lower() != str(artifact.get("sha256", "")).lower():
                continue
            try:
                reads.append(EvidenceRead.model_validate({
                    "evidence_id": evidence_id,
                    "artifact_ref": artifact,
                    "media_content_sha256": record.get("media_content_sha256"),
                    "source_id": str(record.get("source_id") or ""),
                    "timestamps": list(record.get("timestamps") or []),
                    "content": record["content"],
                }))
            except Exception:
                continue
        return reads


class ArtifactReviewReader(ScopedEvidenceReader):
    """Read raw tracks, measurements, OCR, ASR and model quotes, never history."""

    def read_tracks(self, evidence_ids: Iterable[str], **scope: str) -> list[EvidenceRead]:
        return [read for read in self.read_artifacts(evidence_ids, **scope)
                if "track" in read.content or "tracks" in read.content]

    def read_measurements(self, evidence_ids: Iterable[str], **scope: str) -> list[EvidenceRead]:
        return [read for read in self.read_artifacts(evidence_ids, **scope)
                if "measurement" in read.content or "measurements" in read.content]

    def read_ocr(self, evidence_ids: Iterable[str], **scope: str) -> list[EvidenceRead]:
        return [read for read in self.read_artifacts(evidence_ids, **scope)
                if "ocr" in read.content or "text" in read.content]

    def read_asr(self, evidence_ids: Iterable[str], **scope: str) -> list[EvidenceRead]:
        return [read for read in self.read_artifacts(evidence_ids, **scope)
                if "asr" in read.content or "transcript" in read.content]

    def read_model_quotes(self, evidence_ids: Iterable[str], **scope: str) -> list[EvidenceRead]:
        return [read for read in self.read_artifacts(evidence_ids, **scope)
                if "model_quotes" in read.content or "quotes" in read.content]


__all__ = ["ArtifactReviewReader", "ScopedEvidenceReader"]
