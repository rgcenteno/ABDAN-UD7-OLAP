# UD7 · Chuleta de comandos

Resumen de los comandos de la AWS CLI y de las sentencias SQL de la unidad. Las explicaciones están en cada documento.

## Variables

```bash
export AWS_REGION=eu-south-2 username=rgcenteno
export BUCKET=$username-abdan-datalake GLUE_DB=${username}_abdan_tienda
export WG_ATHENA=$username-abdan-athena NS=$username-abdan-ns WG=$username-abdan-wg
export JOB=$username-abdan-etl-ventas
ACCOUNT_ID=$(aws sts get-caller-identity --query Account --output text)
```

## Lago de datos y catálogo (documentos 3 y 9)

```bash
aws s3 mb s3://$BUCKET
aws s3 cp ventas-2026-11.csv s3://$BUCKET/raw/ventas/anio=2026/mes=11/
aws s3 ls s3://$BUCKET/raw/ --recursive --summarize --human-readable

aws glue create-database --database-input "{\"Name\":\"$GLUE_DB\"}"
aws glue create-crawler --name $username-abdan-crawler-raw --role ABDAN-Glue \
    --database-name $GLUE_DB --table-prefix raw_ \
    --targets "{\"S3Targets\":[{\"Path\":\"s3://$BUCKET/raw/\"}]}" \
    --recrawl-policy RecrawlBehavior=CRAWL_NEW_FOLDERS_ONLY \
    --schema-change-policy UpdateBehavior=LOG,DeleteBehavior=LOG
aws glue start-crawler --name $username-abdan-crawler-raw
aws glue get-tables --database-name $GLUE_DB --query "TableList[].Name"
aws glue get-partitions --database-name $GLUE_DB --table-name raw_ventas --query "length(Partitions)"

aws s3api put-bucket-lifecycle-configuration --bucket $BUCKET --lifecycle-configuration file://ciclo-vida.json
aws s3api put-bucket-versioning --bucket $BUCKET --versioning-configuration Status=Enabled
```

## Athena (documentos 4 y 9)

```bash
aws athena create-work-group --name $WG_ATHENA --configuration file://grupo-athena.json
aws athena start-query-execution --work-group $WG_ATHENA \
    --query-execution-context Database=$GLUE_DB --query-string "SELECT count(*) FROM ventas"
aws athena get-query-execution --query-execution-id <id> \
    --query "QueryExecution.{Estado:Status.State,Bytes:Statistics.DataScannedInBytes}"
aws athena get-query-results --query-execution-id <id>
```

```sql
CREATE TABLE ventas (...) PARTITIONED BY (month(fecha_venta))
LOCATION 's3://.../curated/ventas/' TBLPROPERTIES ('table_type'='ICEBERG','format'='parquet');
SELECT * FROM "ventas$snapshots";
SELECT partition, count(*) FROM "ventas$files" GROUP BY partition;
OPTIMIZE ventas REWRITE DATA USING BIN_PACK WHERE fecha_venta >= TIMESTAMP '2026-09-01';
ALTER TABLE ventas SET TBLPROPERTIES ('vacuum_max_snapshot_age_seconds'='1209600');
VACUUM ventas;
SELECT count(*) FROM ventas FOR TIMESTAMP AS OF TIMESTAMP '2026-12-08 07:00:00 UTC';
```

## Trabajos de Glue (documentos 5 y 6)

```bash
aws glue create-job --name $JOB --role ABDAN-Glue --glue-version 5.1 \
    --command Name=glueetl,ScriptLocation=s3://$BUCKET/glue/scripts/etl_ventas.py,PythonVersion=3 \
    --worker-type G.1X --number-of-workers 2 --timeout 15 --default-arguments file://argumentos-etl.json
aws glue start-job-run --job-name $JOB
aws glue get-job-runs --job-name $JOB --max-items 10 \
    --query "JobRuns[].{Inicio:StartedOn,Estado:JobRunState,Segundos:ExecutionTime,Error:ErrorMessage}"
aws logs filter-log-events --log-group-name /aws-glue/jobs/error \
    --log-stream-name-prefix <run-id> --filter-pattern "?ERROR ?Exception"
aws glue create-trigger --name $username-abdan-trg-mensual --type SCHEDULED \
    --schedule "cron(0 6 1 * ? *)" --actions CrawlerName=$username-abdan-crawler-raw --start-on-creation
aws events put-rule --name $username-abdan-etl-fallos --event-pattern file://patron-glue.json
```

## Redshift Serverless (documentos 8, 10 y 13)

```bash
aws redshift-serverless create-namespace --namespace-name $NS --db-name tienda_dw \
    --admin-username admin --manage-admin-password \
    --iam-roles arn:aws:iam::$ACCOUNT_ID:role/ABDAN-Redshift \
    --default-iam-role-arn arn:aws:iam::$ACCOUNT_ID:role/ABDAN-Redshift
aws redshift-serverless create-workgroup --workgroup-name $WG --namespace-name $NS \
    --base-capacity 4 --max-capacity 8 --subnet-ids <subredes> --security-group-ids <sg> \
    --enhanced-vpc-routing --no-publicly-accessible
aws redshift-data execute-statement --workgroup-name $WG --database tienda_dw --sql "SELECT 1"

aws redshift-serverless create-snapshot --namespace-name $NS --snapshot-name <nombre> --retention-period 30
aws redshift-serverless list-recovery-points --namespace-name $NS
aws redshift-serverless restore-table-from-recovery-point --namespace-name $NS --workgroup-name $WG \
    --recovery-point-id <id> --source-database-name tienda_dw --source-schema-name dw \
    --source-table-name ventas --new-table-name ventas_restaurada
aws redshift-serverless create-usage-limit --resource-arn <arn-wg> \
    --usage-type serverless-compute --amount 4 --period daily --breach-action deactivate
```

```sql
COPY dw.producto FROM 's3://.../raw/producto/' IAM_ROLE default FORMAT AS CSV IGNOREHEADER 1;
SELECT * FROM sys_load_error_detail ORDER BY start_time DESC LIMIT 10;
CREATE EXTERNAL SCHEMA lago FROM DATA CATALOG DATABASE 'rgcenteno_abdan_tienda' IAM_ROLE default;
UNLOAD ('SELECT ...') TO 's3://.../exportaciones/x_' IAM_ROLE default FORMAT AS PARQUET;
VACUUM DELETE ONLY dw.ventas; ANALYZE dw.ventas;
SELECT * FROM sys_query_history ORDER BY elapsed_time DESC LIMIT 10;
SELECT * FROM sys_serverless_usage ORDER BY start_time DESC LIMIT 24;
```

## Cifrado, acceso y auditoría (documentos 11 y 12)

```bash
aws kms create-key --description "Clave OLAP"
aws kms create-alias --alias-name alias/$username-abdan-olap --target-key-id <key-id>
aws kms enable-key-rotation --key-id <key-id>
aws s3api put-bucket-encryption --bucket $BUCKET --server-side-encryption-configuration file://cifrado.json
aws redshift-serverless update-namespace --namespace-name $NS --kms-key-id <arn-clave>
aws redshift-serverless update-namespace --namespace-name $NS --log-exports connectionlog userlog useractivitylog

aws lakeformation register-resource --resource-arn arn:aws:s3:::$BUCKET/curated/ventas --use-service-linked-role
aws lakeformation revoke-permissions --principal DataLakePrincipalIdentifier=IAM_ALLOWED_PRINCIPALS \
    --permissions ALL --resource "{\"Table\":{\"DatabaseName\":\"$GLUE_DB\",\"Name\":\"ventas\"}}"
aws lakeformation grant-permissions --principal DataLakePrincipalIdentifier=<arn-rol> --permissions SELECT \
    --resource "{\"TableWithColumns\":{\"DatabaseName\":\"$GLUE_DB\",\"Name\":\"ventas\",\"ColumnWildcard\":{\"ExcludedColumnNames\":[\"coste_unitario\"]}}}"
aws lakeformation list-permissions --resource "{\"Table\":{\"DatabaseName\":\"$GLUE_DB\",\"Name\":\"ventas\"}}"
aws cloudtrail lookup-events --lookup-attributes AttributeKey=EventName,AttributeValue=GrantPermissions
```
