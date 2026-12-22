package ns.stone.sdk;

/**
 * RowKey 约定（与 stone_core/rowkeys.py 一字不差）：
 *
 * t_comment      salt|bv|batch|rpid     salt = MD5(bv+rpid) 首字节 % 16
 * t_dm           salt|bv|progress|dm_id  progress 为 10 位零填充秒
 * t_pain_index   pain_code|salt|bv|batch|rpid
 * t_agg          bv|batch
 * t_review_queue batch|rpid
 */
public final class RowKey {

    public static final String SEP = "|";

    private RowKey() {
    }

    public static String comment(String bv, String batch, String rpid) {
        return HashUtil.hexSalt(bv, rpid) + SEP + bv + SEP + batch + SEP + rpid;
    }

    public static String dm(String bv, long progressSec, String dmId) {
        return HashUtil.hexSalt(bv, dmId) + SEP + bv + SEP
                + String.format("%010d", progressSec) + SEP + dmId;
    }

    public static String painIndex(String painCode, String bv, String batch, String rpid) {
        return painCode + SEP + HashUtil.hexSalt(bv, rpid) + SEP + bv + SEP + batch + SEP + rpid;
    }

    public static String agg(String bv, String batch) {
        return bv + SEP + batch;
    }

    public static String review(String batch, String rpid) {
        return batch + SEP + rpid;
    }

    /** t_comment 16 路 scan 前缀：salt_i|bv|batch，i=0..15。 */
    public static String[] commentScanPrefixes(String bv, String batch) {
        String[] prefixes = new String[16];
        for (int i = 0; i < 16; i++) {
            prefixes[i] = String.format("%02x", i) + SEP + bv + SEP + batch;
        }
        return prefixes;
    }
}
