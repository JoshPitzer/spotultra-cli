from spotultra.core.kit import names, request

CONNECTION = "44444444-4444-4444-4444-444444444444"


def test_a_profiling_payload_folder_is_short_and_distinct_for_each_run():
    payloads = names.route()["payloads"]
    runs = [request.run_id(CONNECTION, step) for step in ("plan", "measure", "joins")] + [request.source_run_id(CONNECTION) for _ in range(3)]
    folders = [request.payload_folder(run) for run in runs]
    assert len(set(folders)) == len(folders)
    assert all(len(folder) == len(payloads["request"].format(digest="")) + payloads["request_digest_chars"] for folder in folders)
    assert len(folders[0]) < len(CONNECTION)
    assert request.payload_folder(runs[0]) == request.payload_folder(runs[0])
