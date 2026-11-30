"""Compare whole-slide plans against a fixed, source-page-labelled public corpus sample."""
import argparse
from collections import Counter, defaultdict
import csv
import gzip
import hashlib
import json
from pathlib import Path
from statistics import median
import subprocess
import sys
import time
import types

from presentation_search.evidence_disk import open_evidence_index
from presentation_search.slide_curation import _fold, _visible, curate_slides


class RoutingExperiment:
    """Local offline alternatives retain original page IDs and exact evidence."""
    def __init__(self,index,mode):
        self.index=index
        self.mode=mode
        self.locations=index.locations
        self.get_page=index.get_page

    def search(self,query,**args):
        if self.mode=="deck-first" and not args.get("source_id"):
            decks=self.index.search_decks(query,limit=4)
            if decks:
                scope={s["source_id"] for s in decks}
                ids={r["page_id"] for r in self.locations() if r["source_id"] in scope}
                args["eligible_page_ids"]=ids & set(args["eligible_page_ids"])
        response=self.index.search(query,**args)
        if self.mode=="neighbors":
            # Give an already-retrieved slide a small boost from an adjacent
            # matching page in the same edition and section. No added claims.
            rows=response["results"]
            strength={(p["source_id"],p["source_sha256"],p.get("section_id"),p["page_number"]):p["score"] for p in rows}
            for p in rows:
                prefix=(p["source_id"],p["source_sha256"],p.get("section_id"))
                n=p["page_number"]
                p["score"]+=.15*max(strength.get((*prefix,n-1),0),strength.get((*prefix,n+1),0))
        return response


def baseline(ref):
    repo=Path(__file__).resolve().parents[1]
    revision=subprocess.check_output(["git","-c",f"safe.directory={repo.as_posix()}","-C",str(repo),
                                     "rev-parse","--verify",ref+"^{commit}"],text=True).strip()
    code=subprocess.check_output(["git","-c",f"safe.directory={repo.as_posix()}","-C",str(repo),"show",
                                  revision+":presentation_search/slide_curation.py"])
    mod=types.ModuleType("presentation_search._frozen_curation")
    mod.__package__="presentation_search"
    sys.modules[mod.__name__]=mod
    exec(compile(code,"frozen slide_curation.py","exec"),mod.__dict__)
    return mod.curate_slides,revision


def inventory(index, allowed, sources):
    sections=Counter()
    exact=defaultdict(list)
    shared_text=defaultdict(list)
    provenance=Counter()
    for location in index.locations():
        key=(location["source_id"],location["page_number"])
        if key not in allowed:
            continue
        page=index.get_page(location["page_id"])
        sections[page.get("section_title") or "(unlabelled)"]+=1
        provenance["dated"]+=bool(page.get("issued"))
        provenance["source_sha256"]+=len(page["source_sha256"])==64
        provenance["named_publisher"]+=bool(sources[key[0]].get("publisher"))
        words=tuple(_fold(_visible(page)).split())
        if len(words)>=15:
            images=tuple(sorted(o["asset_sha256"] for o in page["objects"] if o.get("asset_sha256")))
            exact[words,images].append(key)
            shared_text[words].append(key)
    return {"section_names":dict(sections),"provenance":dict(provenance),
            "identical_long_visible_text_and_images":[v for v in exact.values() if len(v)>1],
            "identical_long_visible_text":[v for v in shared_text.values() if len(v)>1]}


def main(args):
    index=open_evidence_index(args.index)
    labels=json.loads(args.labels.read_bytes())
    coverage=json.loads(gzip.decompress(args.coverage.read_bytes()) if args.coverage.suffix==".gz" else args.coverage.read_bytes())
    with args.catalogue.open(encoding="utf-8-sig",newline="") as stream:
        sources={s["id"]:s for s in csv.DictReader(stream)}
    allowed={(sid,p["page"]) for sid,doc in coverage["sources"].items() for p in doc["pages"] if p["nativeReuse"]}
    blocked={p["page_id"] for p in index.locations() if (p["source_id"],p["page_number"]) not in allowed}
    if args.planning:
        if not args.semantic_model:
            raise ValueError("Provide the fitted SQLite semantic model for the planning comparison.")
        blocked = set()
        methods = {"lexical":(curate_slides,index),
                   "semantic":(curate_slides,open_evidence_index(args.index,semantic_model=args.semantic_model))}
        report = {"scope":"All verified planning candidates","planning_pages":sum(1 for _ in index.locations()),
                  "label_sha256":hashlib.sha256(args.labels.read_bytes().replace(b"\r\n",b"\n")).hexdigest(),
                  "results":{}}
    else:
        old,commit=baseline(args.baseline)
        methods={"baseline":(old,index),"current":(curate_slides,index),
                 "deck-first":(curate_slides,RoutingExperiment(index,"deck-first")),
                 "neighbors":(curate_slides,RoutingExperiment(index,"neighbors"))}
        report={"baseline_commit":commit,"label_sha256":hashlib.sha256(args.labels.read_bytes().replace(b"\r\n",b"\n")).hexdigest(),
                "allowed_pages":len(allowed),"inventory":inventory(index,allowed,sources),"results":{}}
    names={v:k for k,v in labels["sources"].items()}
    for name,(method,engine) in methods.items():
        results=[]
        for case in labels["cases"]:
            scope=[labels["sources"][k] for k in case["scope"]] or None
            start=time.perf_counter()
            plan=method(engine,case["topic"],audience=case["audience"],limit=case["limit"],source_ids=scope,
                        blocked_page_ids=blocked,sources=sources)
            ms=round(1000*(time.perf_counter()-start),1)
            pages=[f"{names.get(p['source_id'],p['source_id'])}:{p['page_number']}" for p in plan["slides"]]
            groups=[g for g,ids in case["groups"].items() if set(ids)&set(pages)]
            relevant=set(k for idx in case["groups"].values() for k in idx)
            selected_sources=Counter(p["source_id"] for p in plan["slides"])
            results.append({"id":case["id"],"pages":pages,"covered_groups":groups,"num_groups":len(case["groups"]),
                            "relevant_pages":len(relevant & set(pages)),"source_editions":len(selected_sources),
                            "max_single_source_share":round(max(selected_sources.values(),default=0)/max(1,len(pages)),3),"ms":ms})
        report["results"][name]={"groups":sum(len(r["covered_groups"]) for r in results),
            "possible":sum(r["num_groups"] for r in results),"fully_covered":sum(len(r["covered_groups"])==r["num_groups"] for r in results if r["num_groups"]),
            "relevant_pages":sum(r["relevant_pages"] for r in results),"selected_pages":sum(len(r["pages"]) for r in results),
            "median_ms":round(median(r["ms"] for r in results),1),"cases":results}
    args.out.write_text(json.dumps(report,indent=2,ensure_ascii=False)+"\n",encoding="utf-8")
    print({k:(v["groups"],v["possible"],v["relevant_pages"],v["selected_pages"]) for k,v in report["results"].items()})


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--index",type=Path,required=True)
    p.add_argument("--coverage",type=Path,default=Path("examples/corpus_release/coverage.json.gz"))
    p.add_argument("--catalogue",type=Path,required=True)
    p.add_argument("--labels",type=Path,default=Path("examples/corpus_release/curation-briefs.json"))
    p.add_argument("--out",type=Path,required=True)
    p.add_argument("--planning",action="store_true",help="Compare lexical and learned ranking on the full planning pool")
    p.add_argument("--semantic-model",type=Path)
    p.add_argument("--baseline",default="9157558")
    main(p.parse_args())
