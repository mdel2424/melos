"""Command-line entry points for catalog, encoders, search, and evaluation."""

import argparse
import json
from pathlib import Path

from .catalog import Catalog, assets, entities, evidence, features, feature_sets, links, relations, reviews
from .config import Settings
from scripts.lastfm_snapshot import SnapshotError


def emit(value):
    print(json.dumps(value, ensure_ascii=False, indent=2, default=str), flush=True)


def main(argv=None):
    parser = argparse.ArgumentParser(prog="melos")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("status")
    p = sub.add_parser("import"); p.add_argument("source", choices=["pilot", "audio", "history"]); p.add_argument("directory", type=Path); p.add_argument("--library", type=Path)
    p = sub.add_parser("export"); p.add_argument("output", type=Path)
    p = sub.add_parser("reviews"); p.add_argument("--status", default="proposed", choices=["proposed","verified","rejected"])
    p = sub.add_parser("review"); p.add_argument("id"); p.add_argument("status", choices=["proposed","verified","rejected"]); p.add_argument("--reason", required=True)
    p = sub.add_parser("encode-audio"); p.add_argument("--backend", choices=["clap", "muq-mulan"], default="clap"); p.add_argument("--limit", type=int); p.add_argument("--segments", type=int, default=3); p.add_argument("--seconds", type=float, default=10); p.add_argument("--revision")
    p = sub.add_parser("train-context"); p.add_argument("--epochs", type=int, default=100); p.add_argument("--dimension", type=int, default=64)
    p = sub.add_parser("search"); p.add_argument("request", type=Path)
    p = sub.add_parser("benchmark-audio"); p.add_argument("--k", type=int, default=10);p.add_argument("--queries",type=int,default=100)
    p = sub.add_parser("ablation"); p.add_argument("request", type=Path)
    sub.add_parser("outcomes")
    p = sub.add_parser("serve"); p.add_argument("--port", type=int, default=8000)
    p = sub.add_parser("extend-lastfm"); p.add_argument("--output", type=Path); p.add_argument("--per-interest", type=int, default=20)
    p = sub.add_parser("scan-library"); p.add_argument("directory",type=Path)
    p = sub.add_parser("index-library"); p.add_argument("directory",type=Path); p.add_argument("--backend",choices=["clap","muq-mulan"],default="clap");p.add_argument("--limit",type=int)
    p = sub.add_parser("enrich-library");p.add_argument("--limit",type=int,default=30)
    args = parser.parse_args(argv)
    settings = Settings.load()
    cat = Catalog(settings.database_url)
    try:
        if args.command == "status":
            emit({"catalog": cat.stats(), "revision": cat.revision(), "openrouter_configured": bool(settings.openrouter_key and settings.openrouter_model)})
        elif args.command == "import":
            from .ingest import import_audio, import_history, import_pilot
            importer = {"pilot": import_pilot, "audio": import_audio, "history": import_history}[args.source]
            emit(importer(cat, args.directory, **({"library": args.library} if args.source == "audio" else {})))
        elif args.command == "export":
            result = {table.name: cat.rows(table) for table in (entities, evidence, relations, links, reviews, assets, features, feature_sets)}
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2))
            emit({"output": str(args.output), "catalog": cat.stats()})
        elif args.command == "reviews":
            emit([{**row, "source": cat.get(entities, row["source_id"])["name"], "target": cat.get(entities, row["target_id"])["name"]} for row in cat.rows(links, status=args.status)])
        elif args.command == "review":
            cat.review(args.id, args.status, args.reason); emit({"id": args.id, "status": args.status})
        elif args.command == "encode-audio":
            from .audio import SegmentConfig, encode_library
            emit(encode_library(cat, settings, args.backend, SegmentConfig(args.segments, args.seconds), args.limit, args.revision, progress=emit))
        elif args.command == "train-context":
            if not 1 <= args.epochs <= 2000 or not 8 <= args.dimension <= 256:
                raise ValueError("Use 1–2,000 epochs and 8–256 dimensions")
            from .context import train_context
            report = train_context(cat, settings, epochs=args.epochs, dimension=args.dimension)
            emit({key: value for key, value in report.items() if not key.endswith("edges")})
        elif args.command == "search":
            from .retrieval import Retriever
            emit(Retriever(cat, settings).search(json.loads(args.request.read_text())))
        elif args.command == "benchmark-audio":
            from .evaluation import audio_benchmark
            if not 1 <= args.k <= 50:
                raise ValueError("Use k between 1 and 50")
            report = audio_benchmark(cat, settings, args.k, args.queries)
            emit({**report, "backends": {key: {k:v for k,v in value.items() if k not in {"queries", "feature_ids"}} for key,value in report["backends"].items()}})
        elif args.command == "ablation":
            from .evaluation import ablation
            emit(ablation(cat, settings, json.loads(args.request.read_text())))
        elif args.command == "outcomes":
            from .evaluation import outcome_report
            emit(outcome_report(cat))
        elif args.command == "serve":
            import uvicorn
            from .web import create_app
            uvicorn.run(create_app(settings, cat), host="127.0.0.1", port=args.port)
        elif args.command == "extend-lastfm":
            from .sources import extend_lastfm
            emit(extend_lastfm(cat, args.output or settings.artifacts / "sources/lastfm-expansion-v1", args.per_interest, progress=emit))
        elif args.command in {"scan-library", "index-library"}:
            from .library import scan_library
            emit(scan_library(cat,args.directory,progress=emit))
            if args.command == "index-library":
                from .audio import encode_library
                emit(encode_library(cat,settings,args.backend,limit=args.limit,progress=emit))
        elif args.command == "enrich-library":
            from .sources import enrich_library
            emit(enrich_library(cat,settings,limit=args.limit,progress=emit))
    except (ValueError, OSError, SnapshotError) as exc:
        parser.exit(1, f"{exc}\n")


if __name__ == "__main__":
    main()
