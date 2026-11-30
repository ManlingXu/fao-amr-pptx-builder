"""Query a compact, corpus-trained latent semantic index without model services."""
from array import array
import hashlib
import json
from math import sqrt

from .evidence_search import _fold, _terms


def tokens(text):
    return {t for t in _terms(_fold(text)) if len(t) >= 2 and not t.isdecimal()}


def cosine(left, right):
    dot = sum(a*b for a,b in zip(left,right))
    norm = sqrt(sum(a*a for a in left) * sum(b*b for b in right))
    return dot/norm if norm else 0.0


class SemanticRanker:
    def __init__(self, path, database):
        data = json.loads(path.read_bytes())
        with database.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        if data.get("version") != 1 or data.get("database_sha256") != digest:
            raise ValueError("Semantic model version or database digest mismatch.")
        self.dimensions = data["dimensions"]
        if type(self.dimensions) is not int or not 1 <= self.dimensions <= 128:
            raise ValueError("Invalid semantic model dimensionality.")
        def vector(values):
            if len(values) != self.dimensions:
                raise ValueError("Incomplete semantic model vector.")
            return array("b",values)
        self.terms = {term:(weight,vector(v)) for term,(weight,v) in data["terms"].items()}
        self.pages = {page:vector(v) for page,v in data["pages"].items()}

    def rerank(self, query, hits):
        features = [self.terms[t] for t in sorted(tokens(query)) if t in self.terms]
        if not features:
            return False
        projection = [sum(weight*v[i] for weight,v in features) for i in range(self.dimensions)]
        for hit in hits:
            vector = self.pages.get(hit["page_id"])
            if vector is None:
                raise ValueError("A ranked original page is missing from the semantic model.")
            similarity = cosine(projection, vector)
            hit["semanticSimilarity"] = round(similarity, 5)
            hit["score"] = round(hit["score"] * (1 + 0.15*max(similarity,0)), 6)
        hits.sort(key=lambda hit:-hit["score"])
        return True
