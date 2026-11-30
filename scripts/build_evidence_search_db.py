"""Build an offline SQLite search snapshot, query native page/deck locations, or measure a snapshot."""
from __future__ import annotations

import argparse
import csv
import json
import platform
import sys
import time
from pathlib import Path
from statistics import median

ROOT = Path(__file__).resolve().parents[1]
if __package__ in (None,""):
    sys.path.insert(0,str(ROOT))

from presentation_search.evidence_disk import build_search_db, open_evidence_index

PROBES = (
    "national veterinary antimicrobial sales in Slovenia",
    "Australia veterinary prescribing benchmarks and reporting",
    "community stewardship training and public awareness",
    "appropriate use of antimicrobials in dairy herds",
    "食品安全 动物 监测",
    "UK veterinary antibiotic sales reporting",
    "governance and reporting for pig farms",
    "financial approvals for an orbital observatory",
)


def process_peak_bytes():
    if sys.platform == "win32":
        import ctypes
        from ctypes import wintypes
        class Counters(ctypes.Structure):
            _fields_ = [("cb",wintypes.DWORD),("page_faults",wintypes.DWORD)] + [
                (n,ctypes.c_size_t) for n in ("peak_working_set","working_set","peak_paged","paged",
                                              "peak_nonpaged","nonpaged","pagefile","peak_pagefile")]
        counters = Counters()
        counters.cb = ctypes.sizeof(counters)
        kernel = ctypes.windll.kernel32
        kernel.GetCurrentProcess.restype = wintypes.HANDLE
        memory_info = ctypes.windll.psapi.GetProcessMemoryInfo
        memory_info.argtypes = (wintypes.HANDLE,ctypes.POINTER(Counters),wintypes.DWORD)
        memory_info.restype = wintypes.BOOL
        if not memory_info(kernel.GetCurrentProcess(),ctypes.byref(counters),counters.cb):
            raise OSError("GetProcessMemoryInfo failed")
        return counters.peak_working_set
    import resource
    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return peak if sys.platform == "darwin" else peak * 1024


def measure(path,repeats):
    before = process_peak_bytes()
    start = time.perf_counter()
    index = open_evidence_index(path)
    startup = time.perf_counter()-start
    rows = list(index.locations())
    latencies, examples = [], []
    for turn in range(repeats):
        for query in PROBES:
            start = time.perf_counter()
            result = index.search(query,limit=5)
            elapsed = (time.perf_counter()-start)*1000
            latencies.append(elapsed)
            if turn == 0:
                examples.append({"query":query,"strategy":result["strategy"],"top5":[
                    [r["source_id"],r["page_number"]] for r in result["results"]]})
    reread = time.perf_counter()
    same = open_evidence_index(path) is index
    reopen_ms = (time.perf_counter()-reread)*1000
    return {"platform":platform.platform(),"python":platform.python_version(),"file_bytes":path.stat().st_size,
            "pages":len(rows),"editions":len({(r["source_id"],r["source_sha256"]) for r in rows}),
            "first_open_ms":round(startup*1000,2),"shared_on_second_open":same,
            "second_open_ms":round(reopen_ms,3),
            "process_peak_before_bytes":before,"process_peak_after_search_bytes":process_peak_bytes(),
            "query_count":len(latencies),"query_ms_median":round(median(latencies),2),
            "query_ms_p95":round(sorted(latencies)[(95*len(latencies)+99)//100-1],2),"probes":examples}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    commands=parser.add_subparsers(dest="command",required=True)
    build=commands.add_parser("build")
    build.add_argument("--manifest",type=Path,required=True)
    build.add_argument("--out",type=Path,required=True)
    build.add_argument("--catalogue",type=Path)
    for command in ("pages","decks","measure"):
        sub=commands.add_parser(command)
        sub.add_argument("--index",type=Path,required=True)
        if command=="measure":
            sub.add_argument("--repeats",type=int,default=3)
            sub.add_argument("--out",type=Path)
        else:
            sub.add_argument("query")
            sub.add_argument("--limit",type=int,default=10)
    args=parser.parse_args()
    if args.command=="build":
        sources={}
        if args.catalogue:
            with args.catalogue.open(encoding="utf-8-sig",newline="") as stream:
                rows=csv.DictReader(stream) if args.catalogue.suffix.lower()==".csv" else json.load(stream)
                sources={r.get("source_id") or r["id"]:r for r in rows}
        started=time.perf_counter()
        result=build_search_db(args.manifest,args.out,sources)
        result.update(build_seconds=round(time.perf_counter()-started,3),peak_process_bytes=process_peak_bytes())
    elif args.command=="measure":
        if not 1 <= args.repeats <= 100:
            parser.error("Use 1 to 100 repeats")
        result=measure(args.index,args.repeats)
    else:
        index=open_evidence_index(args.index)
        if args.command=="decks":
            if not hasattr(index,"search_decks"):
                parser.error("Deck discovery requires a built SQLite search index")
            result=index.search_decks(args.query,limit=args.limit)
        else:
            result=index.search(args.query,limit=args.limit)
    encoded=json.dumps(result,ensure_ascii=False,indent=2)
    if args.command=="measure" and args.out:
        args.out.write_text(encoded+"\n",encoding="utf-8")
    else:
        print(encoded)


if __name__=="__main__":
    main()
