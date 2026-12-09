package com.manaskhare.sanae

import android.app.Activity
import android.content.ClipData
import android.content.ClipDescription
import android.content.ClipboardManager
import android.content.Context
import android.hardware.biometrics.BiometricManager
import android.hardware.biometrics.BiometricPrompt
import android.os.Build
import android.os.CancellationSignal
import android.os.Handler
import android.os.Looper
import android.os.PersistableBundle
import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyPermanentlyInvalidatedException
import android.security.keystore.KeyProperties
import android.util.Base64
import org.json.JSONObject
import java.security.KeyPairGenerator
import java.security.KeyStore
import java.security.MessageDigest
import java.security.PrivateKey
import java.security.spec.MGF1ParameterSpec
import javax.crypto.Cipher
import javax.crypto.spec.GCMParameterSpec
import javax.crypto.spec.OAEPParameterSpec
import javax.crypto.spec.PSource
import javax.crypto.spec.SecretKeySpec

/**
 * The phone's half of Sanae's vault (laptop: sanae/vault.py).
 *
 * An RSA key lives in the Android Keystore (secure hardware) and can only be used right after a
 * strong biometric (fingerprint). Linking sends its PUBLIC key to the laptop, which needs Windows
 * Hello there to approve it; from then on the laptop seals every item to this key. Opening one:
 * fetch the sealed item, fingerprint -> the Keystore unwraps the item's AES key -> AES-GCM here.
 * A readable value never crosses the network, and the phone token alone opens nothing.
 * A newly enrolled fingerprint invalidates the key (link again).
 */
object Vault {
    private const val ALIAS = "sanae-vault"
    const val SHOW_SECONDS = 30

    private fun store() = KeyStore.getInstance("AndroidKeyStore").apply { load(null) }

    fun hasKey(): Boolean = runCatching { store().containsAlias(ALIAS) }.getOrDefault(false)

    fun canUse(context: Context): Boolean {
        val bm = context.getSystemService(BiometricManager::class.java) ?: return false
        return if (Build.VERSION.SDK_INT >= 30) bm.canAuthenticate(BiometricManager.Authenticators.BIOMETRIC_STRONG) == BiometricManager.BIOMETRIC_SUCCESS
        else @Suppress("DEPRECATION") (bm.canAuthenticate() == BiometricManager.BIOMETRIC_SUCCESS)
    }

    /** DER (X.509) public key; makes the key first if there isn't one. */
    fun publicKey(): ByteArray {
        if (!hasKey()) create()
        return store().getCertificate(ALIAS).publicKey.encoded
    }

    private fun create() {
        val spec = KeyGenParameterSpec.Builder(ALIAS, KeyProperties.PURPOSE_DECRYPT)
            .setKeySize(2048)
            .setDigests(KeyProperties.DIGEST_SHA256, KeyProperties.DIGEST_SHA1)
            .setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_RSA_OAEP)
            .setUserAuthenticationRequired(true)
            .setInvalidatedByBiometricEnrollment(true)
            .apply { if (Build.VERSION.SDK_INT >= 30) setUserAuthenticationParameters(0, KeyProperties.AUTH_BIOMETRIC_STRONG) }
            .build()
        KeyPairGenerator.getInstance(KeyProperties.KEY_ALGORITHM_RSA, "AndroidKeyStore").apply { initialize(spec) }.generateKeyPair()
    }

    fun forget() { runCatching { store().deleteEntry(ALIAS) } }

    fun kid(der: ByteArray): String = sha256(der).joinToString("") { "%02x".format(it) }.take(16)

    /** The 6 digits the laptop window shows too (from the key itself). */
    fun code(der: ByteArray): String = VaultLogic.code(sha256(der))

    private fun sha256(b: ByteArray) = MessageDigest.getInstance("SHA-256").digest(b)

    /** A cipher ready for the fingerprint; null = the key was invalidated (new fingerprint added): link again. */
    fun cipher(): Cipher? = try {
        val key = store().getKey(ALIAS, null) as PrivateKey
        Cipher.getInstance("RSA/ECB/OAEPWithSHA-256AndMGF1Padding").apply {
            init(Cipher.DECRYPT_MODE, key, OAEPParameterSpec("SHA-256", "MGF1", MGF1ParameterSpec.SHA1, PSource.PSpecified.DEFAULT))
        }
    } catch (e: KeyPermanentlyInvalidatedException) {
        forget(); null
    }

    fun fingerprint(activity: Activity, cipher: Cipher, label: String, ok: (Cipher) -> Unit, fail: (String) -> Unit) {
        val exec = activity.mainExecutor
        val prompt = BiometricPrompt.Builder(activity)
            .setTitle("Open $label")
            .setSubtitle("${Persona.name(activity)}'s vault")
            .setNegativeButton("Cancel", exec) { _, _ -> fail("Cancelled") }
            .apply { if (Build.VERSION.SDK_INT >= 30) setAllowedAuthenticators(BiometricManager.Authenticators.BIOMETRIC_STRONG) }
            .build()
        prompt.authenticate(BiometricPrompt.CryptoObject(cipher), CancellationSignal(), exec,
            object : BiometricPrompt.AuthenticationCallback() {
                override fun onAuthenticationSucceeded(result: BiometricPrompt.AuthenticationResult) {
                    result.cryptoObject?.cipher?.let(ok) ?: fail("The fingerprint didn't unlock the key")
                }
                override fun onAuthenticationError(code: Int, msg: CharSequence) { fail(msg.toString()) }
            })
    }

    /** The sealed item from the laptop, opened with the unlocked cipher. */
    fun open(unlocked: Cipher, box: JSONObject): String {
        val k = unlocked.doFinal(Base64.decode(box.getString("wk"), Base64.DEFAULT))
        val gcm = Cipher.getInstance("AES/GCM/NoPadding")
        gcm.init(Cipher.DECRYPT_MODE, SecretKeySpec(k, "AES"), GCMParameterSpec(128, Base64.decode(box.getString("nonce"), Base64.DEFAULT)))
        gcm.updateAAD(box.getString("aad").toByteArray())
        val out = String(gcm.doFinal(Base64.decode(box.getString("ct"), Base64.DEFAULT)))
        k.fill(0)
        return out
    }

    /** Copy marked sensitive (hidden in the clipboard preview, kept out of keyboard suggestions), wiped after 30 s. */
    fun copy(context: Context, label: String, value: String) {
        val cm = context.getSystemService(ClipboardManager::class.java) ?: return
        val clip = ClipData.newPlainText(label, value)
        clip.description.extras = PersistableBundle().apply {
            putBoolean(if (Build.VERSION.SDK_INT >= 33) ClipDescription.EXTRA_IS_SENSITIVE else "android.content.extra.IS_SENSITIVE", true)
        }
        cm.setPrimaryClip(clip)
        Handler(Looper.getMainLooper()).postDelayed({
            runCatching {
                if (cm.primaryClip?.getItemAt(0)?.text?.toString() == value) cm.clearPrimaryClip()
            }
        }, SHOW_SECONDS * 1000L)
    }
}

/** Pure parts (JVM-tested): the link code must match sanae/vault.py's link_code(). */
object VaultLogic {
    fun code(digest: ByteArray): String {
        val n = ((digest[0].toLong() and 0xff) shl 24) or ((digest[1].toLong() and 0xff) shl 16) or
                ((digest[2].toLong() and 0xff) shl 8) or (digest[3].toLong() and 0xff)
        return "%06d".format(n % 1_000_000)
    }
}
