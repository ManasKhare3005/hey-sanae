package com.manaskhare.sanae

import android.app.Notification
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.BroadcastReceiver
import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.net.Uri
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.telecom.Connection
import android.telecom.ConnectionRequest
import android.telecom.ConnectionService
import android.telecom.DisconnectCause
import android.telecom.PhoneAccount
import android.telecom.PhoneAccountHandle
import android.telecom.TelecomManager
import androidx.core.app.NotificationCompat
import androidx.core.app.Person
import androidx.core.graphics.drawable.IconCompat
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.launch
import org.json.JSONObject

/** A call she's placing to you, while it rings. */
data class Ring(val id: String, val why: String)

/**
 * She calls you (laptop: calls.py). The laptop's "ring" event becomes a real incoming call
 * through Android's own calling system (a self-managed ConnectionService): it rings on the lock
 * screen, earbuds and the watch can pick it up, and another call takes priority. Picking up
 * starts a live call (CallService). It rings once; missed and declined calls stay quiet.
 */
object Ringer {
    const val NOTIF = 7300
    private const val MISSED = 7301
    val ringing = MutableStateFlow<Ring?>(null)
    @Volatile var connection: SanaeConnection? = null
    private val main = Handler(Looper.getMainLooper())
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.IO)

    fun account(context: Context) =
        PhoneAccountHandle(ComponentName(context, SanaeConnectionService::class.java), "sanae")

    private fun telecom(context: Context) = context.getSystemService(TelecomManager::class.java)

    private fun register(context: Context) {
        telecom(context)?.registerPhoneAccount(PhoneAccount.builder(account(context), Persona.name(context))
            .setCapabilities(PhoneAccount.CAPABILITY_SELF_MANAGED).build())
    }

    /** The laptop's "ring" event: {action: ring|missed|declined, id, why, until_ms}. */
    fun handle(context: Context, data: JSONObject) {
        val id = data.optString("id")
        when (data.optString("action")) {
            "ring" -> {
                val until = data.optLong("until_ms")
                if (until > 0 && System.currentTimeMillis() > until) return       // an old event, replayed
                incoming(context.applicationContext, Ring(id, data.optString("why")), until)
            }
            "missed", "declined" -> if (ringing.value?.id == id) missed(context.applicationContext, quietly = data.optString("action") == "declined")
        }
    }

    private fun incoming(context: Context, ring: Ring, until: Long) {
        if (ringing.value != null || CallState.phase.value != CallPhase.ENDED) return      // already on a call with her
        val tm = telecom(context) ?: return
        runCatching { register(context) }
        if (!tm.isIncomingCallPermitted(account(context))) return                        // on another call
        ringing.value = ring
        val extras = Bundle().apply {
            putBundle(TelecomManager.EXTRA_INCOMING_CALL_EXTRAS, Bundle().apply {
                putString("id", ring.id); putString("why", ring.why)
            })
        }
        runCatching { tm.addNewIncomingCall(account(context), extras) }.onFailure { ringing.value = null; return }
        val left = if (until > 0) until - System.currentTimeMillis() else 45_000L
        main.postDelayed({ if (ringing.value?.id == ring.id) missed(context, quietly = false) }, left.coerceIn(5_000L, 60_000L) + 2_000L)
    }

    /** Telecom asked us to show the ringing screen (or the phone was already in use: it just notifies). */
    fun showUi(context: Context) {
        val ring = ringing.value ?: return
        val nm = context.getSystemService(NotificationManager::class.java)
        val screen = PendingIntent.getActivity(context, 30,
            Intent(context, CallActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK).putExtra(CallActivity.EXTRA_INCOMING, true),
            PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT)
        val answer = PendingIntent.getBroadcast(context, 31, Intent(context, RingReceiver::class.java).setAction(RingReceiver.ANSWER),
            PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT)
        val decline = PendingIntent.getBroadcast(context, 32, Intent(context, RingReceiver::class.java).setAction(RingReceiver.DECLINE),
            PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT)
        val her = Person.Builder().setName(Persona.name(context)).setImportant(true)
            .setIcon(IconCompat.createWithResource(context, R.drawable.face_happy)).build()
        val n = NotificationCompat.Builder(context, SanaeApp.CH_RING)
            .setSmallIcon(R.drawable.ic_stat_sanae)
            .setContentTitle(Persona.name(context))
            .setContentText(if (ring.why.isNotBlank()) "Calling you to ${ring.why}" else "Calling you")
            .setCategory(NotificationCompat.CATEGORY_CALL)
            .setPriority(NotificationCompat.PRIORITY_MAX)
            .setOngoing(true)
            .setFullScreenIntent(screen, true)
            .setContentIntent(screen)
            .setStyle(NotificationCompat.CallStyle.forIncomingCall(her, decline, answer))
            .build()
        n.flags = n.flags or Notification.FLAG_INSISTENT                                 // keeps ringing
        nm.notify(NOTIF, n)
    }

    fun answer(context: Context) {
        val ring = ringing.value ?: return
        ringing.value = null
        context.getSystemService(NotificationManager::class.java).cancel(NOTIF)
        connection?.setActive()
        CallService.start(context, ring.id)
        context.startActivity(Intent(context, CallActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
    }

    fun decline(context: Context) {
        val ring = ringing.value ?: return
        finish(context, DisconnectCause.REJECTED)
        scope.launch { runCatching { SanaeApi.from(Prefs(context))?.raw("POST", "/api/call/ring/${ring.id}/decline") } }
    }

    /** Nobody picked up: stop ringing. Missed calls show once, silently; declined ones not at all. */
    fun missed(context: Context, quietly: Boolean) {
        val ring = ringing.value ?: return
        finish(context, DisconnectCause.MISSED)
        if (quietly) return
        val open = PendingIntent.getActivity(context, 33, Intent(context, MainActivity::class.java),
            PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT)
        context.getSystemService(NotificationManager::class.java).notify(MISSED,
            NotificationCompat.Builder(context, SanaeApp.CH_UPDATE)
                .setSmallIcon(R.drawable.ic_stat_sanae)
                .setContentTitle("Missed call from ${Persona.name(context)}")
                .setContentText(ring.why.ifBlank { "She called when you asked." })
                .setCategory(NotificationCompat.CATEGORY_MISSED_CALL)
                .setSilent(true)
                .setAutoCancel(true)
                .setContentIntent(open)
                .build())
    }

    private fun finish(context: Context, cause: Int) {
        ringing.value = null
        context.getSystemService(NotificationManager::class.java).cancel(NOTIF)
        connection?.let { runCatching { it.setDisconnected(DisconnectCause(cause)); it.destroy() } }
        connection = null
    }

    /** The live call ended (CallService): Android's side of it ends too. */
    fun ended() {
        connection?.let { runCatching { it.setDisconnected(DisconnectCause(DisconnectCause.LOCAL)); it.destroy() } }
        connection = null
    }
}

class SanaeConnection(private val context: Context) : Connection() {
    init {
        connectionProperties = PROPERTY_SELF_MANAGED
        audioModeIsVoip = true
        setAddress(Uri.fromParts("sanae", Persona.name(context), null), TelecomManager.PRESENTATION_ALLOWED)
        setCallerDisplayName(Persona.name(context), TelecomManager.PRESENTATION_ALLOWED)
    }

    override fun onShowIncomingCallUi() = Ringer.showUi(context)
    override fun onAnswer() = Ringer.answer(context)
    override fun onAnswer(videoState: Int) = Ringer.answer(context)
    override fun onReject() = Ringer.decline(context)
    override fun onDisconnect() {
        if (Ringer.ringing.value != null) Ringer.decline(context)
        else { CallService.hangUp(context); Ringer.ended() }
    }
    override fun onAbort() = Ringer.ended()
}

/** Android's calling system asks for her call here (self-managed: our own screens, its ringing rules). */
class SanaeConnectionService : ConnectionService() {
    override fun onCreateIncomingConnection(account: PhoneAccountHandle?, request: ConnectionRequest?): Connection {
        val c = SanaeConnection(applicationContext)
        c.setRinging()
        Ringer.connection = c
        return c
    }

    override fun onCreateIncomingConnectionFailed(account: PhoneAccountHandle?, request: ConnectionRequest?) {
        Ringer.ringing.value = null                  // e.g. a real call is going on
    }
}

/** Answer / Decline on the ringing notification. */
class RingReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        when (intent.action) {
            ANSWER -> Ringer.answer(context.applicationContext)
            DECLINE -> Ringer.decline(context.applicationContext)
        }
    }

    companion object {
        const val ANSWER = "com.manaskhare.sanae.ring.ANSWER"
        const val DECLINE = "com.manaskhare.sanae.ring.DECLINE"
    }
}
