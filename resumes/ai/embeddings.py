"""Persist resume embeddings to pgvector and retrieve relevant chunks at tailoring time.

Flow:
  upload → embed_resume_version(version) → stores vector on ResumeVersion.embedding
  tailor  → retrieve_resume_chunks(version, jd_text) → returns the most relevant bullet texts
"""

import logging

from django.conf import settings

from ..schema import ResumeData, resume_plain_text
from .semantic import EmbeddingUnavailable, OllamaEmbedder, cosine, lexical_similarities

log = logging.getLogger("resumes.embeddings")


def _embedder() -> OllamaEmbedder | None:
    model = str(getattr(settings, "OLLAMA_EMBED_MODEL", "") or "").strip()
    if settings.AI_PROVIDER != "ollama" or not model:
        return None
    return OllamaEmbedder(settings.OLLAMA_BASE_URL, model)


def _resume_chunks(resume: ResumeData) -> list[tuple[str, str]]:
    """Returns [(label, text)] for each meaningful chunk of the resume."""
    chunks = []
    if resume.basics.headline:
        chunks.append(("headline", resume.basics.headline))
    if resume.summary:
        chunks.append(("summary", resume.summary))
    for i, exp in enumerate(resume.experience):
        for j, bullet in enumerate(exp.bullets):
            chunks.append((f"exp[{i}].bullet[{j}]", bullet))
    for i, proj in enumerate(resume.projects):
        for j, bullet in enumerate(proj.bullets):
            chunks.append((f"proj[{i}].bullet[{j}]", bullet))
    for skill_grp in resume.skills:
        chunks.append(("skills", f"{skill_grp.category}: {', '.join(skill_grp.items)}"))
    return chunks


def embed_resume_version(version) -> bool:
    """Compute and store a single embedding vector on the ResumeVersion instance.

    The vector is the mean of all chunk embeddings (headline, summary, bullets, skills).
    Returns True if the vector was saved, False if embeddings are unavailable or the resume is empty.
    """
    try:
        from pgvector.django import VectorField  # noqa: F401 — confirm extension installed
    except ImportError:
        log.warning("embeddings: pgvector package not installed; skipping embedding")
        return False

    embedder = _embedder()
    if embedder is None:
        return False

    resume = version.parsed()
    chunks = _resume_chunks(resume)
    if not chunks:
        return False

    texts = [text for _, text in chunks]
    try:
        vecs = embedder.embed(texts)
    except EmbeddingUnavailable as e:
        log.warning("embeddings: ollama unavailable while embedding resume version %s: %s", version.pk, e)
        return False

    dim = len(vecs[0])
    mean_vec = [sum(v[d] for v in vecs) / len(vecs) for d in range(dim)]

    version.embedding = mean_vec
    version.save(update_fields=["embedding"])
    log.info("embeddings: stored %d-dim vector for ResumeVersion %s", dim, version.pk)
    return True


def retrieve_resume_chunks(version, jd_text: str, *, top_k: int = 10) -> list[str]:
    """Return the top_k resume chunk texts most similar to the job description.

    Falls back to TF-IDF when Ollama is unavailable so tailoring still works without vectors.
    Returns all chunks (no filtering) when the resume is small enough to fit directly.
    """
    resume = version.parsed()
    chunks = _resume_chunks(resume)
    if not chunks or len(chunks) <= top_k:
        return [text for _, text in chunks]

    labels, texts = zip(*chunks)
    embedder = _embedder()
    if embedder is not None:
        try:
            vecs = embedder.embed([jd_text, *texts])
            jd_vec = vecs[0]
            sims = [cosine(jd_vec, v) for v in vecs[1:]]
        except EmbeddingUnavailable:
            sims = lexical_similarities(jd_text, list(texts))
    else:
        sims = lexical_similarities(jd_text, list(texts))

    ranked = sorted(range(len(texts)), key=lambda i: sims[i], reverse=True)
    return [texts[i] for i in ranked[:top_k]]
