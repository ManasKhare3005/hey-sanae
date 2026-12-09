package com.manaskhare.sanae

import org.junit.Assert.assertEquals
import org.junit.Test
import java.security.MessageDigest

class VaultLogicTest {
    private fun sha(s: String) = MessageDigest.getInstance("SHA-256").digest(s.toByteArray())

    @Test fun linkCodeMatchesTheLaptop() {
        // values from sanae/vault.py link_code()
        assertEquals("855359", VaultLogic.code(sha("sanae")))
        assertEquals("184374", VaultLogic.code(sha("phone-key-der")))
    }
}
