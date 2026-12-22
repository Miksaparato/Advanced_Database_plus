package ns.stone.sdk;

import org.apache.hadoop.conf.Configuration;
import org.apache.hadoop.hbase.TableName;
import org.apache.hadoop.hbase.client.Connection;
import org.apache.hadoop.hbase.client.ConnectionFactory;
import org.apache.hadoop.hbase.client.Get;
import org.apache.hadoop.hbase.client.Put;
import org.apache.hadoop.hbase.client.Result;
import org.apache.hadoop.hbase.client.Table;
import org.apache.hadoop.hbase.util.Bytes;

import java.io.Closeable;
import java.io.IOException;
import java.util.ArrayList;
import java.util.Iterator;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Map;
import java.util.Set;

/**
 * 成员A · hbase-sdk 六方法（组间契约）：
 *   putCommentAI / scanComments / scanPainEvidence / scanDiff / putAgg·getAgg / enqueueReview
 */
public class HBaseSdk implements Closeable {

    private static final TableName T_COMMENT = TableName.valueOf("ns_stone:t_comment");
    private static final TableName T_PAIN_INDEX = TableName.valueOf("ns_stone:t_pain_index");
    private static final TableName T_AGG = TableName.valueOf("ns_stone:t_agg");
    private static final TableName T_REVIEW = TableName.valueOf("ns_stone:t_review_queue");

    private static final byte[] CF_A = Bytes.toBytes("a");
    private static final byte[] CF_B = Bytes.toBytes("b");
    private static final byte[] CF_I = Bytes.toBytes("i");
    private static final byte[] CF_G = Bytes.toBytes("g");
    private static final byte[] CF_Q = Bytes.toBytes("q");

    private final Connection conn;

    public HBaseSdk(Configuration conf) throws IOException {
        this.conn = ConnectionFactory.createConnection(conf);
    }

    public void putCommentAI(String rowKey, Map<String, String> aiCols) throws IOException {
        Put put = new Put(Bytes.toBytes(rowKey));
        for (Map.Entry<String, String> e : aiCols.entrySet()) {
            put.addColumn(CF_A, Bytes.toBytes(e.getKey()), Bytes.toBytes(e.getValue()));
        }
        try (Table t = conn.getTable(T_COMMENT)) {
            t.put(put);
        }
    }

    public Iterator<Row> scanComments(String bv, String batch) {
        return ScanMerger.merge(conn, T_COMMENT, RowKey.commentScanPrefixes(bv, batch), CF_B);
    }

    public Iterator<Row> scanPainEvidence(String painCode, String bv, String batch) {
        String[] prefixes = new String[16];
        for (int i = 0; i < 16; i++) {
            prefixes[i] = painCode + RowKey.SEP + String.format("%02x", i)
                    + RowKey.SEP + bv + RowKey.SEP + batch;
        }
        return ScanMerger.merge(conn, T_PAIN_INDEX, prefixes, CF_I);
    }

    public DiffResult scanDiff(String bv, String batchOld, String batchNew) {
        Set<String> oldRpids = collectRpids(bv, batchOld);
        Set<String> newRpids = collectRpids(bv, batchNew);
        Set<String> added = new LinkedHashSet<>(newRpids);
        added.removeAll(oldRpids);
        Set<String> removed = new LinkedHashSet<>(oldRpids);
        removed.removeAll(newRpids);
        return new DiffResult(new ArrayList<>(added), new ArrayList<>(removed));
    }

    private Set<String> collectRpids(String bv, String batch) {
        Set<String> rpids = new LinkedHashSet<>();
        Iterator<Row> it = scanComments(bv, batch);
        while (it.hasNext()) {
            String[] parts = it.next().rowKey().split("\\|");
            if (parts.length == 4) {
                rpids.add(parts[3]);
            }
        }
        return rpids;
    }

    public void putAgg(String bv, String batch, String aggJson) throws IOException {
        Put put = new Put(Bytes.toBytes(RowKey.agg(bv, batch)));
        put.addColumn(CF_G, Bytes.toBytes("data"), Bytes.toBytes(aggJson));
        try (Table t = conn.getTable(T_AGG)) {
            t.put(put);
        }
    }

    public String getAgg(String bv, String batch) throws IOException {
        try (Table t = conn.getTable(T_AGG)) {
            Result r = t.get(new Get(Bytes.toBytes(RowKey.agg(bv, batch))).addFamily(CF_G));
            byte[] v = r.getValue(CF_G, Bytes.toBytes("data"));
            return v == null ? null : Bytes.toString(v);
        }
    }

    public void enqueueReview(String batch, String rpid, String content,
                              String labels, String conf) throws IOException {
        Put put = new Put(Bytes.toBytes(RowKey.review(batch, rpid)));
        put.addColumn(CF_Q, Bytes.toBytes("content"), Bytes.toBytes(content));
        put.addColumn(CF_Q, Bytes.toBytes("labels"), Bytes.toBytes(labels));
        put.addColumn(CF_Q, Bytes.toBytes("conf"), Bytes.toBytes(conf));
        put.addColumn(CF_Q, Bytes.toBytes("status"), Bytes.toBytes("pending"));
        try (Table t = conn.getTable(T_REVIEW)) {
            t.put(put);
        }
    }

    @Override
    public void close() throws IOException {
        if (conn != null) {
            conn.close();
        }
    }
}
