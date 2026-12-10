"""Write scored releases to BigQuery with the Storage Write API (default stream).

Rows are encoded as protobuf messages whose descriptor is built at runtime from the table's
JSON schema, so there is no generated _pb2 module to keep in sync.
"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any

from google.protobuf import descriptor_pb2, descriptor_pool, message_factory

SCHEMA = json.loads((Path(__file__).parent / "release_scores_schema.json").read_text())
_FDP = descriptor_pb2.FieldDescriptorProto
_TYPES = {
    "STRING": _FDP.TYPE_STRING,
    "FLOAT": _FDP.TYPE_DOUBLE,
    "BOOLEAN": _FDP.TYPE_BOOL,
    "TIMESTAMP": _FDP.TYPE_INT64,  # microseconds since epoch
    "INTEGER": _FDP.TYPE_INT64,
}


def build_descriptor() -> descriptor_pb2.DescriptorProto:
    msg = descriptor_pb2.DescriptorProto(name="ReleaseScore")
    for i, col in enumerate(SCHEMA, start=1):
        label = _FDP.LABEL_REPEATED if col.get("mode") == "REPEATED" else _FDP.LABEL_OPTIONAL
        msg.field.add(name=col["name"], number=i, type=_TYPES[col["type"]], label=label)
    return msg


def _message_class() -> Any:
    fdp = descriptor_pb2.FileDescriptorProto(
        name="release_score.proto", package="radar", syntax="proto2"
    )
    fdp.message_type.add().CopyFrom(build_descriptor())
    pool = descriptor_pool.DescriptorPool()
    pool.Add(fdp)
    return message_factory.GetMessageClass(pool.FindMessageTypeByName("radar.ReleaseScore"))


ReleaseScore = _message_class()


def to_proto(row: dict[str, Any]) -> bytes:
    m = ReleaseScore()
    for col in SCHEMA:
        v = row.get(col["name"])
        if v is None:
            continue
        if col["type"] == "TIMESTAMP":
            if isinstance(v, str):
                v = datetime.fromisoformat(v)
            v = int(v.timestamp() * 1_000_000)
        if col.get("mode") == "REPEATED":
            getattr(m, col["name"]).extend(v)
        else:
            setattr(m, col["name"], v)
    return bytes(m.SerializeToString())


class StorageWriteSink:
    def __init__(self, project: str, dataset: str = "stream", table: str = "release_scores"):
        from google.cloud import bigquery_storage_v1

        self.client = bigquery_storage_v1.BigQueryWriteClient()
        self.stream = f"projects/{project}/datasets/{dataset}/tables/{table}/streams/_default"

    def write(self, rows: list[dict[str, Any]]) -> None:
        from google.cloud.bigquery_storage_v1 import types

        proto_rows = types.ProtoRows(serialized_rows=[to_proto(r) for r in rows])
        schema = types.ProtoSchema(proto_descriptor=build_descriptor())
        request = types.AppendRowsRequest(
            write_stream=self.stream,
            proto_rows=types.AppendRowsRequest.ProtoData(writer_schema=schema, rows=proto_rows),
        )
        for resp in self.client.append_rows(iter([request])):
            if resp.error.code:
                raise RuntimeError(f"append failed: {resp.error.message}")
            break
