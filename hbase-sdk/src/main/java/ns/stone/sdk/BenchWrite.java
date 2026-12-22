package ns.stone.sdk;

import org.apache.hadoop.conf.Configuration;
import org.apache.hadoop.hbase.HRegionLocation;
import org.apache.hadoop.hbase.TableName;
import org.apache.hadoop.hbase.client.BufferedMutator;
import org.apache.hadoop.hbase.client.BufferedMutatorParams;
import org.apache.hadoop.hbase.client.Connection;
import org.apache.hadoop.hbase.client.ConnectionFactory;
import org.apache.hadoop.hbase.client.Put;
import org.apache.hadoop.hbase.client.RegionLocator;
import org.apache.hadoop.hbase.client.Table;
import org.apache.hadoop.hbase.util.Bytes;

import java.util.ArrayList;
import java.util.Collections;
import java.util.HashMap;
import java.util.List;
import java.util.Map;

/**
 * 成员A · A3 写入压测（连真实 HBase）。
 * 用法：java -cp ... ns.stone.sdk.BenchWrite <zkHost:port> <rows> <bv> <batch>
 * 验收：10 万条写入单 region 占比 ≤15%，P99 写延迟 <50ms。
 */
public final class BenchWrite {

    private static final TableName T_COMMENT = TableName.valueOf("ns_stone:t_comment");
    private static final byte[] CF_B = Bytes.toBytes("b");

    private BenchWrite() {
    }

    public static void main(String[] args) throws Exception {
        String zk = args.length > 0 ? args[0] : "localhost:2181";
        int rows = args.length > 1 ? Integer.parseInt(args[1]) : 100_000;
        String bv = args.length > 2 ? args[2] : "BV1bench000";
        String batch = args.length > 3 ? args[3] : "20260105";

        Configuration conf = new Configuration();
        conf.set("hbase.zookeeper.quorum", zk.split(":")[0]);
        conf.set("hbase.zookeeper.property.clientPort", zk.split(":")[1]);

        try (Connection conn = ConnectionFactory.createConnection(conf)) {
            double p99 = measureP99PutLatency(conn, bv, batch, 1000);
            long start = System.currentTimeMillis();
            Map<String, Integer> regionCount = bulkWrite(conn, bv, batch, rows);
            long elapsed = System.currentTimeMillis() - start;

            System.out.printf("P99 写延迟: %.2f ms%n", p99);
            System.out.printf("批量写入 %d 条耗时 %d ms，吞吐 %.0f 条/s%n",
                    rows, elapsed, rows * 1000.0 / Math.max(elapsed, 1));
            int maxCount = regionCount.values().stream().mapToInt(Integer::intValue).max().orElse(0);
            System.out.printf("Region 数: %d，单 region 最大写入占比: %.1f%%（阈值 15%%）%n",
                    regionCount.size(), rows == 0 ? 0 : maxCount * 100.0 / rows);
            System.out.println("各 region 写入分布: " + regionCount);
        }
    }

    private static double measureP99PutLatency(Connection conn, String bv, String batch, int sample)
            throws Exception {
        List<Long> lat = new ArrayList<>(sample);
        try (Table table = conn.getTable(T_COMMENT)) {
            for (int i = 0; i < sample; i++) {
                String rpid = "sample-" + i;
                Put put = new Put(Bytes.toBytes(RowKey.comment(bv, batch, rpid)));
                put.addColumn(CF_B, Bytes.toBytes("content"), Bytes.toBytes("压测样例"));
                long t0 = System.nanoTime();
                table.put(put);
                lat.add((System.nanoTime() - t0) / 1_000_000);
            }
        }
        Collections.sort(lat);
        return lat.get((int) (lat.size() * 0.99));
    }

    private static Map<String, Integer> bulkWrite(Connection conn, String bv, String batch, int rows)
            throws Exception {
        Map<String, Integer> regionCount = new HashMap<>();
        try (BufferedMutator mutator = conn.getBufferedMutator(
                new BufferedMutatorParams(T_COMMENT).writeBufferSize(2 * 1024 * 1024));
             RegionLocator locator = conn.getRegionLocator(T_COMMENT)) {
            for (int i = 0; i < rows; i++) {
                String rpid = String.valueOf(1_000_000 + i);
                byte[] key = Bytes.toBytes(RowKey.comment(bv, batch, rpid));
                Put put = new Put(key);
                put.addColumn(CF_B, Bytes.toBytes("content"), Bytes.toBytes("压测内容-" + i));
                mutator.mutate(put);

                HRegionLocation loc = locator.getRegionLocation(key);
                regionCount.merge(loc.getRegion().getRegionNameAsString(), 1, Integer::sum);
            }
        }
        return regionCount;
    }
}
