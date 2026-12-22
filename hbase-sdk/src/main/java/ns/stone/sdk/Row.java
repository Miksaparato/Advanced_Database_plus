package ns.stone.sdk;

import java.util.Collections;
import java.util.LinkedHashMap;
import java.util.Map;

/** 对 HBase Result 的轻量封装，屏蔽 HBase 类型。列以 "family:qualifier" 取值。 */
public final class Row {

    private final String rowKey;
    private final Map<String, String> columns;

    public Row(String rowKey, Map<String, String> columns) {
        this.rowKey = rowKey;
        this.columns = Collections.unmodifiableMap(new LinkedHashMap<>(columns));
    }

    public String rowKey() {
        return rowKey;
    }

    public String get(String family, String qualifier) {
        return columns.get(family + ":" + qualifier);
    }

    public Map<String, String> columns() {
        return columns;
    }

    @Override
    public String toString() {
        return "Row{" + rowKey + " -> " + columns + "}";
    }
}
