package ns.stone.sdk;

import java.util.List;

/** scanDiff 返回：新增 / 移除的 rpid 集合。 */
public final class DiffResult {

    private final List<String> added;
    private final List<String> removed;

    public DiffResult(List<String> added, List<String> removed) {
        this.added = added;
        this.removed = removed;
    }

    public List<String> added() {
        return added;
    }

    public List<String> removed() {
        return removed;
    }
}
