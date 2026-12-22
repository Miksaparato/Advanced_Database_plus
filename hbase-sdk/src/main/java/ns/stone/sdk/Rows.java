package ns.stone.sdk;

import org.apache.hadoop.hbase.Cell;
import org.apache.hadoop.hbase.CellUtil;
import org.apache.hadoop.hbase.client.Result;
import org.apache.hadoop.hbase.util.Bytes;

import java.util.LinkedHashMap;
import java.util.Map;

/** Result → Row 转换。 */
final class Rows {

    private Rows() {
    }

    static Row fromResult(Result result) {
        Map<String, String> cols = new LinkedHashMap<>();
        for (Cell cell : result.listCells()) {
            String key = Bytes.toString(CellUtil.cloneFamily(cell)) + ":"
                    + Bytes.toString(CellUtil.cloneQualifier(cell));
            cols.put(key, Bytes.toString(CellUtil.cloneValue(cell)));
        }
        return new Row(Bytes.toString(result.getRow()), cols);
    }
}
