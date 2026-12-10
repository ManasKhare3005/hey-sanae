package com.manaskhare.sanae

import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test
import java.io.ByteArrayOutputStream

class LiveAudioTest {
    private fun le32(v: Int) = byteArrayOf(v.toByte(), (v shr 8).toByte(), (v shr 16).toByte(), (v shr 24).toByte())
    private fun le16(v: Int) = byteArrayOf(v.toByte(), (v shr 8).toByte())

    private fun wav(rate: Int, pcm: ByteArray, extra: ByteArray = ByteArray(0)): ByteArray {
        val out = ByteArrayOutputStream()
        out.write("RIFF".toByteArray()); out.write(le32(36 + extra.size + pcm.size)); out.write("WAVE".toByteArray())
        out.write("fmt ".toByteArray()); out.write(le32(16)); out.write(le16(1)); out.write(le16(1))
        out.write(le32(rate)); out.write(le32(rate * 2)); out.write(le16(2)); out.write(le16(16))
        out.write(extra)
        out.write("data".toByteArray()); out.write(le32(pcm.size)); out.write(pcm)
        return out.toByteArray()
    }

    @Test fun readsRateAndSamples() {
        val pcm = byteArrayOf(1, 2, 3, 4)
        val w = Wav.parse(wav(22050, pcm))!!
        assertEquals(22050, w.rate)
        assertArrayEquals(pcm, w.pcm)
    }

    @Test fun skipsOtherChunks() {
        val list = "LIST".toByteArray() + le32(3) + byteArrayOf(9, 9, 9, 0)        // odd length + pad byte
        val w = Wav.parse(wav(24000, byteArrayOf(5, 6), list))!!
        assertEquals(24000, w.rate)
        assertArrayEquals(byteArrayOf(5, 6), w.pcm)
    }

    @Test fun rejectsNonsense() {
        assertNull(Wav.parse(ByteArray(0)))
        assertNull(Wav.parse("hello there, not audio".toByteArray()))
    }
}
