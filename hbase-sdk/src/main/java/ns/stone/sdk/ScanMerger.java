package ns.stone.sdk;

import org.apache.hadoop.hbase.TableName;
import org.apache.hadoop.hbase.client.Connection;
import org.apache.hadoop.hbase.client.Result;
import org.apache.hadoop.hbase.client.ResultScanner;
import org.apache.hadoop.hbase.client.Scan;
import org.apache.hadoop.hbase.client.Table;
import org.apache.hadoop.hbase.util.Bytes;

import java.io.IOException;
import java.util.ArrayList;
import java.util.Comparator;
import java.util.Iterator;
import java.util.List;
import java.util.NoSuchElementException;
import java.util.PriorityQueue;
import java.util.concurrent.Callable;
import java.util.concurrent.ExecutionException;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.Future;

/** 16 路并发 scan 归并：每个 salt 前缀并发 scan，服务端结果已排序，客户端堆归并。 */
final class ScanMerger {

    private ScanMerger() {
    }

    static Iterator<Row> merge(Connection conn, TableName tableName,
                               String[] prefixes, byte[] family) {
        ExecutorService pool = Executors.newFixedThreadPool(prefixes.length);
        try {
            List<Future<List<Row>>> futures = new ArrayList<>();
            for (String prefix : prefixes) {
                futures.add(pool.submit(new ScanTask(conn, tableName, prefix, family)));
            }
            List<Iterator<Row>> iters = new ArrayList<>();
            for (Future<List<Row>> f : futures) {
                iters.add(f.get().iterator());
            }
            return new MergeIterator(iters);
        } catch (InterruptedException e) {
            Thread.currentThread().interrupt();
            throw new IllegalStateException("scan 被中断", e);
        } catch (ExecutionException e) {
            throw new IllegalStateException("scan 子任务失败", e.getCause());
        } finally {
            pool.shutdown();
        }
    }

    private static final class ScanTask implements Callable<List<Row>> {
        private final Connection conn;
        private final TableName tableName;
        private final String prefix;
        private final byte[] family;

        ScanTask(Connection conn, TableName tableName, String prefix, byte[] family) {
            this.conn = conn;
            this.tableName = tableName;
            this.prefix = prefix;
            this.family = family;
        }

        @Override
        public List<Row> call() throws IOException {
            List<Row> rows = new ArrayList<>();
            try (Table table = conn.getTable(tableName);
                 ResultScanner scanner = table.getScanner(
                         new Scan().setRowPrefixFilter(Bytes.toBytes(prefix)).addFamily(family))) {
                for (Result r : scanner) {
                    rows.add(Rows.fromResult(r));
                }
            }
            return rows;
        }
    }

    private static final class MergeIterator implements Iterator<Row> {
        private final PriorityQueue<Entry> heap;
        private Row next;

        MergeIterator(List<Iterator<Row>> iters) {
            this.heap = new PriorityQueue<>(Comparator.comparing((Entry e) -> e.row.rowKey()));
            for (Iterator<Row> it : iters) {
                if (it.hasNext()) {
                    heap.add(new Entry(it.next(), it));
                }
            }
            advance();
        }

        private void advance() {
            next = null;
            if (!heap.isEmpty()) {
                Entry e = heap.poll();
                next = e.row;
                if (e.iter.hasNext()) {
                    heap.add(new Entry(e.iter.next(), e.iter));
                }
            }
        }

        @Override
        public boolean hasNext() {
            return next != null;
        }

        @Override
        public Row next() {
            if (next == null) {
                throw new NoSuchElementException();
            }
            Row current = next;
            advance();
            return current;
        }
    }

    private static final class Entry {
        final Row row;
        final Iterator<Row> iter;

        Entry(Row row, Iterator<Row> iter) {
            this.row = row;
            this.iter = iter;
        }
    }
}
