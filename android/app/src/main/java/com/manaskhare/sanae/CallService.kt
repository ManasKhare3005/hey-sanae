package com.manaskhare.sanae

import android.app.Notification
import android.app.PendingIntent
import android.app.Service
import android.content.Context
import android.content.Intent
import android.content.pm.ServiceInfo
import android.os.Build
import android.os.IBinder
import androidx.core.app.NotificationCompat
import androidx.core.content.ContextCompat
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.cancel
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.launch
import okhttp3.Request
import okhttp3.Response
import okhttp3.WebSocket
import okhttp3.WebSocketListener
import okio.ByteString
import okio.ByteString.Companion.toByteString
import org.json.JSONObject

enum class CallPhase { CONNECTING, LISTENING, THINKING, SPEAKING, MUTED, ENDED }

/** What the call screen shows. */
object CallState {
    val phase = MutableStateFlow(CallPhase.ENDED)
    val heard = MutableStateFlow("")
    val reply = MutableStateFlow("")
    val emotion = MutableStateFlow("")
    val error = MutableStateFlow("")
    val level = MutableStateFlow(0f)
    var startedAt = 0L
    @Volatile var muted = false
}

/**
 * A live call with her, like an online call: the mic streams to the laptop the whole time over
 * one WebSocket (/api/call/live) and her reply comes back sentence by sentence, so she starts
 * talking after her first sentence. Talk over her and she stops. Runs in a foreground service so
 * it keeps going with the screen off or the app closed. Ends on "Hang up", when she hears bye,
 * or when the laptop can't be reached.
 */
class CallService : Service() {
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.IO)
    private var socket: WebSocket? = null
    private var mic: LiveMic? = null
    private var player: LivePlayer? = null
    @Volatile private var endAfterPlaying = false
    @Volatile private var newTurn = true
    @Volatile private var ended = false

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        if (intent?.action == ACTION_HANG_UP) {
            hangUp()
            return START_NOT_STICKY
        }
        val n = notification()
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) startForeground(ID, n, ServiceInfo.FOREGROUND_SERVICE_TYPE_MICROPHONE)
        else startForeground(ID, n)
        if (socket == null) connect(intent?.getStringExtra(EXTRA_RING).orEmpty())
        return START_NOT_STICKY
    }

    private fun connect(ring: String) {
        val prefs = Prefs(this)
        val api = SanaeApi.from(prefs) ?: return fail("Pair with your laptop first.")
        ended = false
        CallState.apply { phase.value = CallPhase.CONNECTING; heard.value = ""; reply.value = ""; error.value = ""; muted = false }
        CallState.startedAt = System.currentTimeMillis()
        CallRoute.begin(this)
        player = LivePlayer(onDrained = ::drained)
        val req = Request.Builder().url(api.liveCallUrl(ring)).build()
        socket = SanaeApi.http.newWebSocket(req, object : WebSocketListener() {
            override fun onOpen(webSocket: WebSocket, response: Response) {
                mic = LiveMic { pcm -> if (!CallState.muted) webSocket.send(pcm.toByteString()) }.also { it.start() }
                scope.launch { while (!ended) { CallState.level.value = mic?.level ?: 0f; delay(60) } }
            }

            override fun onMessage(webSocket: WebSocket, bytes: ByteString) {
                player?.enqueue(bytes.toByteArray())
                CallState.phase.value = CallPhase.SPEAKING
            }

            override fun onMessage(webSocket: WebSocket, text: String) = message(JSONObject(text))

            override fun onFailure(webSocket: WebSocket, t: Throwable, response: Response?) {
                if (!ended) fail(if (CallState.phase.value == CallPhase.CONNECTING)
                    "Can't reach your laptop. Is it on, with Sanae and Tailscale running?"
                    else "Lost the laptop, so the call ended.")
            }

            override fun onClosed(webSocket: WebSocket, code: Int, reason: String) {
                if (!ended) hangUp()
            }
        })
    }

    private fun message(m: JSONObject) {
        when (m.optString("type")) {
            "say" -> {
                val s = m.optString("text")
                CallState.reply.value = if (newTurn) s else (CallState.reply.value + " " + s).trim()
                newTurn = false
                CallState.error.value = ""
            }
            "emotion" -> CallState.emotion.value = m.optString("emotion")
            "speech" -> if (!CallState.muted) CallState.phase.value = CallPhase.LISTENING
            "heard" -> {
                CallState.heard.value = m.optString("text")
                newTurn = true
                CallState.phase.value = CallPhase.THINKING
            }
            "stop" -> {                                    // you talked over her
                player?.flush()
                CallState.phase.value = CallPhase.LISTENING
            }
            "done" -> {
                if (m.optBoolean("end")) endAfterPlaying = true
                if (player?.playing != true) drained()
            }
            "end" -> {
                endAfterPlaying = true
                if (player?.playing != true) hangUp()
            }
            "error" -> CallState.error.value = m.optString("text")
        }
    }

    /** Everything she said has been heard: tell the laptop (it listens normally again). */
    private fun drained() {
        socket?.send("{\"type\":\"played\"}")
        if (endAfterPlaying) return hangUp()
        CallState.phase.value = if (CallState.muted) CallPhase.MUTED else CallPhase.LISTENING
    }

    private fun fail(why: String) {
        CallState.error.value = why
        hangUp()
    }

    private fun hangUp() {
        if (ended && socket == null) { stopSelf(); return }
        ended = true
        CallState.phase.value = CallPhase.ENDED
        mic?.stop(); mic = null
        player?.release(); player = null
        socket?.let { runCatching { it.send("{\"type\":\"bye\"}"); it.close(1000, "bye") } }
        socket = null
        CallRoute.end(this)
        Ringer.ended()                                     // her call through Android's calling system ends too
        stopForeground(STOP_FOREGROUND_REMOVE)
        stopSelf()
    }

    override fun onDestroy() {
        if (!ended) hangUp()
        scope.cancel()
        super.onDestroy()
    }

    private fun notification(): Notification {
        val open = PendingIntent.getActivity(this, 0, Intent(this, CallActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP),
            PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT)
        val hang = PendingIntent.getService(this, 1, Intent(this, CallService::class.java).setAction(ACTION_HANG_UP),
            PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT)
        return NotificationCompat.Builder(this, SanaeApp.CH_RECORD)
            .setSmallIcon(R.drawable.ic_stat_sanae)
            .setContentTitle("On a call with ${Persona.name(this)}")
            .setUsesChronometer(true)
            .setWhen(System.currentTimeMillis())
            .setOngoing(true)
            .setCategory(NotificationCompat.CATEGORY_CALL)
            .setContentIntent(open)
            .addAction(0, "Hang up", hang)
            .build()
    }

    companion object {
        const val ID = 7200
        const val ACTION_HANG_UP = "com.manaskhare.sanae.HANG_UP"
        const val EXTRA_RING = "ring"

        /** `ring`: the id of a call she placed (you picked up); empty when you call her. */
        fun start(context: Context, ring: String = "") {
            CallState.phase.value = CallPhase.CONNECTING
            ContextCompat.startForegroundService(context, Intent(context, CallService::class.java).putExtra(EXTRA_RING, ring))
        }

        fun hangUp(context: Context) {
            context.startService(Intent(context, CallService::class.java).setAction(ACTION_HANG_UP))
        }
    }
}
