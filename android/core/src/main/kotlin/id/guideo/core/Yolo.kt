package id.guideo.core

import ai.onnxruntime.OnnxTensor
import ai.onnxruntime.OrtEnvironment
import ai.onnxruntime.OrtSession
import ai.onnxruntime.TensorInfo
import java.nio.ByteBuffer
import java.nio.ByteOrder
import java.nio.FloatBuffer
import kotlin.math.floor
import kotlin.math.max
import kotlin.math.min
import kotlin.math.roundToInt

/** Gambar mentah 0xAARRGGBB, baris demi baris. */
class Frame(val pixels: IntArray, val width: Int, val height: Int)

/** Kotak x1, y1, x2, y2 dalam piksel gambar asli. */
class Detection(val cls: Int, val conf: Float, val box: FloatArray)

/**
 * YOLOv5 yang sama dengan di vest. Langkahnya HARUS sama dengan sbc/guardian/vision/detector.py
 * (letterbox, obj*kelas, NMS per kelas); dibandingkan langsung oleh YoloTest.
 */
class Yolo(model: ByteArray, threads: Int) : AutoCloseable {
    private val env = OrtEnvironment.getEnvironment()
    private val session: OrtSession
    private val inputName: String
    val width: Int
    val height: Int
    private val input: FloatBuffer

    init {
        session = OrtSession.SessionOptions().use {
            it.setIntraOpNumThreads(threads)
            it.addConfigEntry("session.intra_op.allow_spinning", "0") // thread tidur di sela frame, supaya HP tidak panas
            env.createSession(model, it)
        }
        val (name, node) = session.inputInfo.entries.first()
        val shape = (node.info as TensorInfo).shape
        require(shape.size == 4 && shape[1] == 3L && shape[2] in 32..1280 && shape[3] in 32..1280) { "ukuran model tidak dikenal" }
        inputName = name
        height = shape[2].toInt()
        width = shape[3].toInt()
        input = ByteBuffer.allocateDirect(3 * width * height * 4).order(ByteOrder.nativeOrder()).asFloatBuffer()
    }

    fun detect(f: Frame, conf: Float, iou: Float): List<Detection> {
        val ratio = min(height / f.height.toDouble(), width / f.width.toDouble())
        val w = Math.rint(f.width * ratio).toInt()
        val h = Math.rint(f.height * ratio).toInt()
        val left = ((width - w) / 2.0 - 0.1).roundToInt()
        val top = ((height - h) / 2.0 - 0.1).roundToInt()
        fill(f, w, h, left, top)
        OnnxTensor.createTensor(env, input, longArrayOf(1, 3, height.toLong(), width.toLong())).use { tensor ->
            session.run(mapOf(inputName to tensor)).use { out ->
                val t = out[0] as OnnxTensor
                return pick(t.floatBuffer, t.info.shape.last().toInt(), conf, iou).map { d ->
                    val b = d.box
                    Detection(d.cls, d.conf, FloatArray(4) { i ->
                        val (pad, limit) = if (i % 2 == 0) left to f.width else top to f.height
                        ((b[i] - pad) / ratio).coerceIn(0.0, limit.toDouble()).toFloat()
                    })
                }
            }
        }
    }

    /** Gambar diperkecil ke w x h (bilinear seperti cv2), di tengah bingkai abu-abu, lalu RGB 0..1 per kanal. */
    private fun fill(f: Frame, w: Int, h: Int, left: Int, top: Int) {
        val plane = width * height
        for (i in 0 until 3 * plane) input.put(i, 114 / 255f)
        val same = w == f.width && h == f.height
        for (y in 0 until h) {
            val sy = ((y + 0.5) * f.height / h - 0.5).coerceIn(0.0, f.height - 1.0)
            val y0 = floor(sy).toInt()
            val y1 = min(y0 + 1, f.height - 1)
            val fy = (sy - y0).toFloat()
            for (x in 0 until w) {
                val at = (top + y) * width + left + x
                if (same) {
                    val p = f.pixels[y * f.width + x]
                    for (c in 0..2) input.put(c * plane + at, (p shr (16 - 8 * c) and 255) / 255f)
                    continue
                }
                val sx = ((x + 0.5) * f.width / w - 0.5).coerceIn(0.0, f.width - 1.0)
                val x0 = floor(sx).toInt()
                val x1 = min(x0 + 1, f.width - 1)
                val fx = (sx - x0).toFloat()
                val a = f.pixels[y0 * f.width + x0]; val b = f.pixels[y0 * f.width + x1]
                val c2 = f.pixels[y1 * f.width + x0]; val d = f.pixels[y1 * f.width + x1]
                for (c in 0..2) {
                    val s = 16 - 8 * c
                    val up = (a shr s and 255) * (1 - fx) + (b shr s and 255) * fx
                    val down = (c2 shr s and 255) * (1 - fx) + (d shr s and 255) * fx
                    input.put(c * plane + at, (up * (1 - fy) + down * fy).roundToInt() / 255f)
                }
            }
        }
    }

    /** Baris keluaran: cx, cy, w, h, obj, kelas... */
    private fun pick(p: FloatBuffer, cols: Int, conf: Float, iou: Float): List<Detection> {
        val found = ArrayList<Detection>()
        for (r in 0 until p.remaining() / cols) {
            val o = r * cols
            val obj = p[o + 4]
            if (obj <= conf) continue
            var cls = 0
            for (c in 1 until cols - 5) if (p[o + 5 + c] > p[o + 5 + cls]) cls = c
            val score = obj * p[o + 5 + cls]
            if (score <= conf) continue
            val (cx, cy) = p[o] to p[o + 1]
            val (hw, hh) = p[o + 2] / 2 to p[o + 3] / 2
            found += Detection(cls, score, floatArrayOf(cx - hw, cy - hh, cx + hw, cy + hh))
        }
        found.sortByDescending { it.conf }
        val keep = ArrayList<Detection>()
        for (d in found) {
            if (keep.size == MAX) break
            if (keep.none { it.cls == d.cls && overlap(it.box, d.box) > iou }) keep += d
        }
        return keep
    }

    private fun overlap(a: FloatArray, b: FloatArray): Float {
        val inter = max(0f, min(a[2], b[2]) - max(a[0], b[0])) * max(0f, min(a[3], b[3]) - max(a[1], b[1]))
        return inter / ((a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter + 1e-9f)
    }

    override fun close() = session.close()

    private companion object { const val MAX = 50 } // = MAX_DETS di sbc/guardian/vision/assist.py
}
