try:
    import notebookutils as kit_nbu
except ImportError:
    from notebookutils import mssparkutils as kit_nbu


def load_request():
    try:
        return json.loads(kit_nbu.fs.head(request_file, spark_rules()["head_bytes"]))
    except Exception:
        return {}


def spark_main():
    req = load_request()
    lakehouse = req.get("lakehouse") or {}
    if not lakehouse.get("lakehouse_id"):
        return json.dumps({"status": settings()["statuses"]["failed"], "error": message("no_request")})
    workspace = lakehouse.get("workspace_id") or kit_nbu.runtime.context[spark_rules()["workspace_context_key"]]
    engine = SparkEngine(spark, workspace, lakehouse["lakehouse_id"], kit_nbu.fs)
    try:
        return run_request(engine, req, pipeline_round)
    except Exception:
        import traceback

        if req.get("run_id"):
            engine.put_file(run_file(req["run_id"], "error"), traceback.format_exc())
        raise
    finally:
        engine.close()


kit_nbu.notebook.exit(spark_main())
