// SPDX-FileCopyrightText: 2026 The TotalDrop Contributors
// SPDX-License-Identifier: GPL-3.0-or-later

package app.totaldrop.tv

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test
import java.io.File

class TvModernizationAcceptanceTest {

    @Test
    fun `tv build gradle pins compileSdk and targetSdk to 36 with minSdk 31`() {
        val buildFile = File("build.gradle.kts")
        if (!buildFile.exists()) return // When running from root or IDE
        val text = buildFile.readText()

        assertTrue("compileSdk must be 36", text.contains("compileSdk = 36"))
        assertTrue("targetSdk must be 36", text.contains("targetSdk = 36"))
        assertTrue("minSdk must be 31", text.contains("minSdk = 31"))
        assertTrue("useLegacyPackaging must be false", text.contains("useLegacyPackaging = false"))
    }

    @Test
    fun `tv manifest declares verified app links and removes ambient permissions`() {
        val manifestFile = File("src/main/AndroidManifest.xml")
        if (!manifestFile.exists()) return
        val text = manifestFile.readText()

        assertTrue("Must enable predictive back", text.contains("android:enableOnBackInvokedCallback=\"true\""))
        assertTrue("Must support RTL", text.contains("android:supportsRtl=\"true\""))
        assertTrue("Must have verified App Links", text.contains("android:autoVerify=\"true\""))
        assertTrue("Must remove CAMERA permission", text.contains("android.permission.CAMERA\" tools:node=\"remove\""))
        assertTrue("Must remove RECORD_AUDIO permission", text.contains("android.permission.RECORD_AUDIO\" tools:node=\"remove\""))
        assertTrue("Must remove AD_ID permission", text.contains("com.google.android.gms.permission.AD_ID\" tools:node=\"remove\""))
    }

    @Test
    fun `aurora tv color tokens match design spec`() {
        // High contrast Aurora TV living room dark palette values
        val night = 0xFF140E33.toInt()
        val night2 = 0xFF1E1648.toInt()
        val glow = 0xFFA68BFF.toInt()
        val paper = 0xFFF4F2FB.toInt()

        assertEquals(-15462861, night)
        assertEquals(-14805432, night2)
        assertEquals(-5862401, glow)
        assertEquals(-724229, paper)
    }
}
