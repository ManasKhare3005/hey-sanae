package com.manaskhare.sanae

import android.annotation.SuppressLint
import android.content.Context
import android.media.AudioAttributes
import android.media.AudioDeviceInfo
import android.media.AudioFormat
import android.media.AudioManager
import android.media.AudioRecord
import android.media.AudioTrack
import android.media.MediaRecorder
import android.media.audiofx.AcousticEchoCanceler
import android.media.audiofx.NoiseSuppressor
import android.os.Build
import java.util.concurrent.LinkedBlockingQueue
import java.util.concurrent.TimeUnit
import kotlin.math.sqrt

/** One WAV's PCM16 mono samples and rate (her sentences arrive one WAV each). Pure: JVM-tested. */
class Wav(val rate: Int, val pcm: ByteArray) {
    companion object {
        /** Finds the "fmt " and "data" chunks instead of assuming a 44-byte header. */
        fun parse(b: ByteArray): Wav? {
            if (b.size < 12 || String(b, 0, 4) != "RIFF" || String(b, 8, 4) != "WAVE") return null
            var i = 12
            var rate = 0
            while (i + 8 <= b.size) {
                val id = String(b, i, 4)
                val len = le32(b, i + 4)
                val body = i + 8
                if (id == "fmt " && body + 8 <= b.size) rate = le32(b, body + 4)
                if (id == "data") {
                    val end = minOf(b.size, body + len)
                    return if (rate > 0) Wav(rate, b.copyOfRange(body, end)) else null
                }
                i = body + len + (len and 1)
            }
            return null
        }

        private fun le32(b: ByteArray, at: Int) =
            (b[at].toInt() and 0xff) or ((b[at + 1].toInt() and 0xff) shl 8) or
                ((b[at + 2].toInt() and 0xff) shl 16) or ((b[at + 3].toInt() and 0xff) shl 24)
    }
}

/**
 * The phone's mic for a call: 16 kHz PCM16 in 100 ms pieces, through the voice-call input so the
 * phone's echo canceller takes her voice out (that's what lets you talk over her).
 */
class LiveMic(private val onPcm: (ByteArray) -> Unit) {
    @Volatile var level = 0f
        private set
    @Volatile private var running = false
    private var record: AudioRecord? = null
    private val effects = mutableListOf<android.media.audiofx.AudioEffect>()

    @SuppressLint("MissingPermission")   // the call screen asks for RECORD_AUDIO first
    fun start() {
        val min = AudioRecord.getMinBufferSize(RATE, AudioFormat.CHANNEL_IN_MONO, AudioFormat.ENCODING_PCM_16BIT)
        val rec = AudioRecord(MediaRecorder.AudioSource.VOICE_COMMUNICATION, RATE, AudioFormat.CHANNEL_IN_MONO,
                              AudioFormat.ENCODING_PCM_16BIT, maxOf(min, RATE))
        record = rec
        if (AcousticEchoCanceler.isAvailable()) AcousticEchoCanceler.create(rec.audioSessionId)?.let { it.enabled = true; effects += it }
        if (NoiseSuppressor.isAvailable()) NoiseSuppressor.create(rec.audioSessionId)?.let { it.enabled = true; effects += it }
        rec.startRecording()
        running = true
        Thread({
            val buf = ByteArray(RATE / 10 * 2)
            while (running) {
                val n = rec.read(buf, 0, buf.size)
                if (n <= 0) continue
                var sum = 0.0
                for (k in 0 until n / 2) {
                    val s = ((buf[2 * k + 1].toInt() shl 8) or (buf[2 * k].toInt() and 0xff)).toShort().toDouble()
                    sum += s * s
                }
                level = (sqrt(sum / (n / 2).coerceAtLeast(1)) / 3000.0).coerceIn(0.0, 1.0).toFloat()
                onPcm(buf.copyOf(n))
            }
        }, "call-mic").start()
    }

    fun stop() {
        running = false
        effects.forEach { runCatching { it.release() } }
        effects.clear()
        record?.let { runCatching { it.stop() }; it.release() }
        record = null
        level = 0f
    }

    companion object { const val RATE = 16000 }
}

/**
 * Plays her sentences one after another as they arrive. flush() silences her at once (you
 * talked over her); onDrained fires when everything queued has actually been heard.
 */
class LivePlayer(private val onDrained: () -> Unit) {
    private val q = LinkedBlockingQueue<Wav>()
    @Volatile private var track: AudioTrack? = null
    @Volatile private var flushing = false
    @Volatile private var running = true
    private val pending = java.util.concurrent.atomic.AtomicInteger(0)   // sentences not fully written yet
    /** True from the moment a sentence arrives until it has been heard (a "done" right after the last
     *  WAV used to find the queue not yet picked up and report "played" before she'd said a word). */
    @Volatile var playing = false
        private set

    init { Thread({ loop() }, "call-player").start() }

    fun enqueue(wav: ByteArray) {
        val w = Wav.parse(wav) ?: return
        pending.incrementAndGet()
        playing = true
        q.put(w)
    }

    fun flush() {
        q.clear()
        pending.set(0)
        flushing = true
        track?.let { runCatching { it.pause() } }       // silent now; the loop empties it
        playing = false
    }

    fun release() {
        running = false
        q.clear()
        track?.let { runCatching { it.stop() }; runCatching { it.release() } }
        track = null
    }

    private fun loop() {
        var rate = 0
        var written = 0L
        while (running) {
            if (flushing) {
                track?.let { runCatching { it.flush(); it.play() } }
                written = 0
                flushing = false
            }
            val w = q.poll(80, TimeUnit.MILLISECONDS)
            if (w == null) {
                val t = track
                if (playing && pending.get() == 0 && t != null && (t.playbackHeadPosition.toLong() and 0xffffffffL) >= written) {
                    playing = false
                    onDrained()
                }
                continue
            }
            if (track == null || w.rate != rate) {
                track?.let { runCatching { it.stop() }; it.release() }
                track = make(w.rate)
                rate = w.rate
                written = 0
            }
            val t = track ?: continue
            var off = 0
            while (off < w.pcm.size && running && !flushing) {
                val n = t.write(w.pcm, off, minOf(4096, w.pcm.size - off), AudioTrack.WRITE_NON_BLOCKING)
                if (n < 0) break
                if (n == 0) { Thread.sleep(10); continue }
                off += n
                written += n / 2
            }
            pending.updateAndGet { maxOf(0, it - 1) }
        }
    }

    private fun make(rate: Int): AudioTrack {
        val min = AudioTrack.getMinBufferSize(rate, AudioFormat.CHANNEL_OUT_MONO, AudioFormat.ENCODING_PCM_16BIT)
        return AudioTrack.Builder()
            .setAudioAttributes(AudioAttributes.Builder().setUsage(AudioAttributes.USAGE_VOICE_COMMUNICATION)
                                    .setContentType(AudioAttributes.CONTENT_TYPE_SPEECH).build())
            .setAudioFormat(AudioFormat.Builder().setEncoding(AudioFormat.ENCODING_PCM_16BIT).setSampleRate(rate)
                                .setChannelMask(AudioFormat.CHANNEL_OUT_MONO).build())
            .setBufferSizeInBytes(maxOf(min, rate / 5 * 2))              // ~200 ms: a flush cuts her off quickly
            .setTransferMode(AudioTrack.MODE_STREAM)
            .build().also { it.play() }
    }
}

/** Call audio goes through the voice-call path (echo cancelling): earbuds if any are connected, else the speaker. */
object CallRoute {
    private val HEADSETS = listOf(AudioDeviceInfo.TYPE_BLUETOOTH_SCO, AudioDeviceInfo.TYPE_BLE_HEADSET,
                                  AudioDeviceInfo.TYPE_WIRED_HEADSET, AudioDeviceInfo.TYPE_WIRED_HEADPHONES,
                                  AudioDeviceInfo.TYPE_USB_HEADSET)

    fun begin(context: Context) {
        val am = context.getSystemService(AudioManager::class.java) ?: return
        am.mode = AudioManager.MODE_IN_COMMUNICATION
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) {
            val devices = am.availableCommunicationDevices
            val pick = HEADSETS.firstNotNullOfOrNull { type -> devices.firstOrNull { it.type == type } }
                ?: devices.firstOrNull { it.type == AudioDeviceInfo.TYPE_BUILTIN_SPEAKER }
            pick?.let { am.setCommunicationDevice(it) }
        } else {
            @Suppress("DEPRECATION")
            am.isSpeakerphoneOn = !am.isWiredHeadsetOn && !am.isBluetoothScoOn
        }
    }

    fun end(context: Context) {
        val am = context.getSystemService(AudioManager::class.java) ?: return
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) am.clearCommunicationDevice()
        else @Suppress("DEPRECATION") run { am.isSpeakerphoneOn = false }
        am.mode = AudioManager.MODE_NORMAL
    }
}
