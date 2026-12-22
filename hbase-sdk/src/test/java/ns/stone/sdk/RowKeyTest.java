package ns.stone.sdk;

import org.junit.jupiter.api.Test;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertTrue;

/** RowKey / salt 单元测试（无需集群）。含交接文档 §1.2 对拍向量。 */
class RowKeyTest {

    @Test
    void saltIsStableAndInRange() {
        assertEquals(HashUtil.hexSalt("BV1P10DEMO01", "7300000000000001"),
                HashUtil.hexSalt("BV1P10DEMO01", "7300000000000001"));
        for (int i = 0; i < 1000; i++) {
            int s = HashUtil.salt("BV" + i, "id" + i);
            assertTrue(s >= 0 && s < 16);
        }
    }

    // ---- 交接文档 §1.2 对拍向量（MD5 首字节 % 16）----
    @Test
    void handoffSaltVectors() {
        assertEquals("0d", HashUtil.hexSalt("BV1P10DEMO01", "7300000000000001"));
        assertEquals("00", HashUtil.hexSalt("BV1P10DEMO01", "882026010500"));
    }

    @Test
    void handoffCommentRowKey() {
        assertEquals("0d|BV1P10DEMO01|20260105|7300000000000001",
                RowKey.comment("BV1P10DEMO01", "20260105", "7300000000000001"));
    }

    @Test
    void handoffDmRowKey() {
        assertEquals("00|BV1P10DEMO01|0000000012|882026010500",
                RowKey.dm("BV1P10DEMO01", 12, "882026010500"));
    }

    @Test
    void handoffPainIndexRowKey() {
        assertEquals("NOISE|0d|BV1P10DEMO01|20260105|7300000000000001",
                RowKey.painIndex("NOISE", "BV1P10DEMO01", "20260105", "7300000000000001"));
    }

    @Test
    void aggAndReviewRowKey() {
        assertEquals("BV1P10DEMO01|20260105", RowKey.agg("BV1P10DEMO01", "20260105"));
        assertEquals("20260105|7300000000000001", RowKey.review("20260105", "7300000000000001"));
    }

    @Test
    void commentScanPrefixesCoverAllSalts() {
        String[] prefixes = RowKey.commentScanPrefixes("BV1P10DEMO01", "20260105");
        assertEquals(16, prefixes.length);
        assertEquals("00|BV1P10DEMO01|20260105", prefixes[0]);
        assertEquals("0f|BV1P10DEMO01|20260105", prefixes[15]);
    }
}
