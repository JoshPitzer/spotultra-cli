def run_request(engine, request, pipeline_round):
    if request.get("source"):
        return source_step(engine, parse_request(request), as_int(pipeline_round) or 0)
    return run_profile(engine, request)
