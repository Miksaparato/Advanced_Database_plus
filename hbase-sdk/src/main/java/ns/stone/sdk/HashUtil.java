package ns.stone.sdk;

import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;

/**
 * 与 stone_core/rowkeys.py 一致的 salt 哈希：
 * {@code salt = MD5(bv + str(id)) 首字节 & 0xFF % 16}，输出两位小写十六进制。
 *
 * 跨语言对齐是硬约束：两端都必须用 MD5 首字节，不能用 Java hashCode 或 MD5 前 4 字节。
 */
public final class HashUtil {

    private HashUtil() {
    }

    /** 返回 0..15 的盐值。 */
    public static int salt(String bv, String id) {
        byte[] d = md5(bv + id);
        return (d[0] & 0xFF) % 16;
    }

    /** 两位小写十六进制 salt，如 "0d"。 */
    public static String hexSalt(String bv, String id) {
        return String.format("%02x", salt(bv, id));
    }

    private static byte[] md5(String s) {
        try {
            return MessageDigest.getInstance("MD5").digest(s.getBytes(StandardCharsets.UTF_8));
        } catch (NoSuchAlgorithmException e) {
            throw new IllegalStateException("MD5 not available", e);
        }
    }
}
