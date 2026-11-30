"""Fit and freeze a small latent semantic reranker from an existing evidence SQLite file."""
import argparse
from collections import Counter
import hashlib
import json
import math
from pathlib import Path
import sqlite3
import tempfile
import zlib

from presentation_search.semantic_ranker import tokens


def train(database, output):
    import numpy as np  # Required only on the build machine.
    with database.open("rb") as file:
        digest = hashlib.file_digest(file,"sha256").hexdigest()
    docs, frequency = [], Counter()
    with sqlite3.connect(database.resolve().as_uri()+"?mode=ro",uri=True) as db:
        for page_id, payload in db.execute("SELECT page_id,payload FROM pages ORDER BY page_id"):
            page = json.loads(zlib.decompress(payload))
            counts = Counter({t:3 for t in tokens(page["title"])})
            for obj in page["objects"]:
                counts.update(tokens(obj.get("text") or ""))
            docs.append((page_id,counts))
            frequency.update(counts.keys())
    if not docs:
        raise ValueError("A semantic model needs indexed slides.")
    floor = 1 if len(docs)<50 else 3
    vocab = sorted((t for t,n in frequency.items() if n>=floor),key=lambda t:(-frequency[t],t))[:4096]
    if not vocab:
        raise ValueError("The corpus contains no trainable slide terms.")
    rows={t:i for i,t in enumerate(vocab)}
    idf=[math.log((1+len(docs))/(1+frequency[t]))+1 for t in vocab]
    matrix=np.zeros((len(docs),len(vocab)),dtype=np.float32)
    for i,(_,counts) in enumerate(docs):
        for t,n in counts.items():
            j=rows.get(t)
            if j is not None:
                matrix[i,j]=(1+math.log(n))*idf[j]
    matrix/=np.maximum(np.linalg.norm(matrix,axis=1,keepdims=True),1e-8)
    dims=min(32,*matrix.shape)
    rng=np.random.default_rng(20261201)
    sample=rng.standard_normal((matrix.shape[1],min(dims+8,*matrix.shape)),dtype=np.float32)
    q,_=np.linalg.qr(matrix@sample)
    q,_=np.linalg.qr(matrix@(matrix.T@q))
    _,_,axes=np.linalg.svd(q.T@matrix,full_matrices=False)
    axes=axes[:dims].T
    # A query folds into the same term space with the original IDF weights.
    # Preserve relative axis lengths across terms with a shared quantization scale.
    terms=np.rint(axes*(127/max(float(abs(axes).max()),1e-8))).astype(np.int8)
    pages=matrix@axes
    pages=np.rint(127*pages/np.maximum(np.max(abs(pages),axis=1,keepdims=True),1e-8)).astype(np.int8)
    model={"version":1,"database_sha256":digest,"dimensions":dims,
           "terms":{t:[round(idf[i],6),terms[i].tolist()] for i,t in enumerate(vocab)},
           "pages":{p:pages[i].tolist() for i,(p,_) in enumerate(docs)}}
    output.parent.mkdir(exist_ok=True,parents=True)
    with tempfile.NamedTemporaryFile(mode="w",dir=output.parent,delete=False,encoding="utf-8") as file:
        temporary=Path(file.name)
        try:
            json.dump(model,file,ensure_ascii=False,separators=(",",":"))
        except BaseException:
            file.close()
            temporary.unlink(missing_ok=True)
            raise
    try:
        temporary.replace(output)
    finally:
        temporary.unlink(missing_ok=True)
    return {"fit_pages":len(docs),"vocabulary":len(vocab),"dimensions":dims,"bytes":output.stat().st_size,"index_sha256":digest}


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("database",type=Path)
    cli.add_argument("output",type=Path)
    args=cli.parse_args()
    print(json.dumps(train(args.database,args.output)))
