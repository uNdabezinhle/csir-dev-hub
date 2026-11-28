#!/bin/sh
# Idempotent MinIO bootstrap: backup bucket (versioning + ILM expiry) and a backup user limited to that bucket.
set -eu
export HOME=/tmp MC_CONFIG_DIR=/tmp/.mc
for i in $(seq 1 30); do mc alias set local http://minio:9000 "$MINIO_ROOT_USER" "$MINIO_ROOT_PASSWORD" >/dev/null 2>&1 && break; sleep 2; done
B="$BACKUP_S3_BUCKET"
mc mb --ignore-existing "local/$B"
mc version enable "local/$B" >/dev/null
mc ilm rule ls "local/$B" 2>/dev/null | grep -q "Expire" || mc ilm rule add --expire-days "$BACKUP_S3_RETENTION_DAYS" --noncurrent-expire-days 7 "local/$B" >/dev/null
cat > /tmp/policy.json <<JSON
{"Version":"2012-10-17","Statement":[
 {"Effect":"Allow","Action":["s3:ListBucket","s3:GetBucketLocation","s3:ListBucketVersions"],"Resource":["arn:aws:s3:::$B"]},
 {"Effect":"Allow","Action":["s3:PutObject","s3:GetObject","s3:DeleteObject","s3:AbortMultipartUpload","s3:ListMultipartUploadParts"],"Resource":["arn:aws:s3:::$B/*"]}]}
JSON
mc admin policy create local devhub-backup /tmp/policy.json >/dev/null 2>&1 || true
if [ -n "$BACKUP_S3_ACCESS_KEY" ] && [ -n "$BACKUP_S3_SECRET_KEY" ]; then
  mc admin user add local "$BACKUP_S3_ACCESS_KEY" "$BACKUP_S3_SECRET_KEY" >/dev/null
  mc admin policy attach local devhub-backup --user "$BACKUP_S3_ACCESS_KEY" >/dev/null 2>&1 || true
fi
echo "minio-init: bucket $B ready (versioned, expire after ${BACKUP_S3_RETENTION_DAYS}d), backup user configured"
