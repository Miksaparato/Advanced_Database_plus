# 成员A · Java hbase-sdk（A-4 bridge 选项）

组间契约的 Java 侧实现；RowKey / salt 与 [`stone_core/rowkeys.py`](../stone_core/rowkeys.py) 一字不差。
若后端采用「方式1」（Java bridge），把本 SDK 的方法暴露为 HTTP/RPC 即可；后端默认「方式2」
（Python `happybase`）已由 [`HbaseRepository`](../backend/app/repositories/hbase_repo.py) 直接实现，本 SDK 供其它调用方/压测用。

## 六方法

```java
HBaseSdk sdk = new HBaseSdk(conf);
sdk.putCommentAI(rowKey, Map.of("pain_codes", "BASESTATION_LEAK", "conf", "0.900"));
Iterator<Row> rows = sdk.scanComments(bv, batch);          // 16 路并发归并
Iterator<Row> ev   = sdk.scanPainEvidence(code, bv, batch);
DiffResult diff    = sdk.scanDiff(bv, batchOld, batchNew); // {added, removed}
sdk.putAgg(bv, batch, aggJson);  String agg = sdk.getAgg(bv, batch);
sdk.enqueueReview(batch, rpid, content, labels, conf);
```

## salt 公式（跨语言硬约束）

```
salt = MD5(bv + str(id)) 首字节 & 0xFF % 16   → 两位小写十六进制
```

## 构建 / 测试 / 压测

```bash
cd hbase-sdk
mvn test                                   # 含交接文档 §1.2 对拍向量
mvn -q -DskipTests package
mvn -q -DskipTests dependency:copy-dependencies
java -cp "target/classes:target/dependency/*" ns.stone.sdk.BenchWrite <zkHost:port> 100000 BV1bench000 20260105
```
