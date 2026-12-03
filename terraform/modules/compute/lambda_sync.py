"""AWS Lambda synchronization worker for SQS -> DynamoDB Idempotency Ledger."""

import json
import os
import time

import boto3
from botocore.exceptions import ClientError

dynamodb = boto3.resource("dynamodb")
TABLE_NAME = os.environ.get("IDEMPOTENCY_TABLE", "")


def handler(event, _context):
    table = dynamodb.Table(TABLE_NAME)
    processed = 0
    deduplicated = 0

    for record in event.get("Records", []):
        body = json.loads(record["body"])
        idem_key = body["idempotency_key"]
        tx_id = body["transaction_id"]
        now_epoch = int(time.time())

        try:
            table.put_item(
                Item={
                    "idempotency_key": idem_key,
                    "transaction_id": tx_id,
                    "entity_id": body.get("entity_id", ""),
                    "created_at": now_epoch,
                    "expires_at": now_epoch + 86400 * 30,
                },
                ConditionExpression="attribute_not_exists(idempotency_key)",
            )
            processed += 1
        except ClientError as exc:
            if exc.response["Error"]["Code"] == "ConditionalCheckFailedException":
                deduplicated += 1
            else:
                raise

    return {"processed": processed, "deduplicated": deduplicated}
