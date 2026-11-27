import json
from urllib.parse import parse_qs

from kit_test_support import SourceLake, _source_cells

from spotultra.core.kit import request as kit_request


class Workshop:
    def __init__(self):
        self.token = "two/?+ first"
        self.bad = None
        self.calls = []
        self.lake = SourceLake()
        self.cells = _source_cells()
        self.lake.protocol_reply = lambda path, limit: self.lake.answers.get(path)

    def get(self, item):
        path, query = item["path"], parse_qs(item.get("query", ""))
        self.calls.append((path, query))
        if path == "assets/catalog":
            ids = ["rack.a", "rack/a"]
            if "resume" in query:
                assert query["resume"] == [self.token]
                if self.bad == "page":
                    return "{}"
                ids = ["third"]
            rows = [{"ref": i, "stats": "none" if i == "third" else "available", "props": [{"key": "reading", "shape": "float"}]} for i in ids]
            return json.dumps({"response": {"assets": rows}, "after": None if ids == ["third"] else self.token})
        assert path == "metrics"
        identity = query["asset"][0]
        return json.dumps({"samples": {} if self.bad == "count" else {"total": {"rack.a": 17, "rack/a": 0}[identity]}})

    def pipeline(self, req):
        rid = req["run_id"]
        self.cells["request_file"] = kit_request.source_request_file(rid, req)
        for i in range(4):
            if i:
                batch = json.loads(self.lake.files[self.cells["run_file"](rid, "next")])
                if not batch:
                    break
                for item in batch:
                    self.lake.answers[self.cells["answers_folder"](rid) + "/" + item["file"]] = self.get(item)
            self.cells["run_request"](self.lake, req, i)
        return json.loads(self.lake.files[kit_request.result_file(rid)])
