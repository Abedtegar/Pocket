package id.guideo.core

import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assume.assumeTrue
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder
import java.io.File
import javax.imageio.ImageIO

internal fun frame(bytes: ByteArray): Frame {
    val i = ImageIO.read(bytes.inputStream())
    return Frame(i.getRGB(0, 0, i.width, i.height, null, 0, i.width), i.width, i.height)
}

/** YOLO di HP harus memberi jawaban yang sama dengan detektor vest (model aktif di config.yaml). */
class YoloTest {
    @get:Rule val tmp = TemporaryFolder()

    @Test fun `hasil sama dengan detektor vest`() {
        val py = System.getenv("GUARDIAN_PY").orEmpty()
        assumeTrue("GUARDIAN_PY tidak diisi", py.isNotEmpty())
        val p = ProcessBuilder(py, "src/test/python/yolo_ref.py", tmp.root.path).redirectErrorStream(true).start()
        val log = p.inputStream.bufferedReader().readText()
        assertEquals(log, 0, p.waitFor())
        val ref = JSONObject(File(tmp.root, "ref.json").readText())
        var total = 0
        Yolo(File(ref.getString("model")).readBytes(), 2).use { yolo ->
            for (case in ref.getJSONArray("cases").map { it as JSONObject }) {
                val name = case.getString("file")
                val got = yolo.detect(frame(File(tmp.root, name).readBytes()), 0.1f, 0.45f)
                val want = case.getJSONArray("dets").map { it as JSONObject }
                val text = "$name: ${got.map { "${it.cls} ${it.conf} ${it.box.toList()}" }} bukan $want"
                assertEquals(text, want.size, got.size)
                want.zip(got).forEach { (w, g) ->
                    assertEquals(text, w.getInt("cls"), g.cls)
                    assertEquals(text, w.getDouble("conf"), g.conf.toDouble(), 0.02)
                    for (i in 0..3) assertEquals(text, w.getJSONArray("box").getDouble(i), g.box[i].toDouble(), 2.0)
                }
                total += got.size
            }
        }
        assertEquals("contoh gambarnya harus berisi benda", true, total >= 6)
    }
}
