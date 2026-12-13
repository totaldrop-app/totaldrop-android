// SPDX-FileCopyrightText: 2026 The TotalDrop Contributors
// SPDX-License-Identifier: GPL-3.0-or-later

package app.totaldrop.tv

import androidx.compose.ui.graphics.Color
import androidx.tv.material3.ExperimentalTvMaterial3Api
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotEquals
import org.junit.Assert.assertTrue
import org.junit.Test
import java.io.File

@OptIn(ExperimentalTvMaterial3Api::class)
class TvModernizationAcceptanceTest {

    private fun resolveTvModuleFile(relativePath: String): File {
        val direct = File(relativePath)
        if (direct.isFile) return direct
        val fromRepoRoot = File("ui-android-tv/$relativePath")
        if (fromRepoRoot.isFile) return fromRepoRoot
        return direct
    }

    @Test
    fun `tv build gradle pins compileSdk and targetSdk to 36 with minSdk 31`() {
        val buildFile = resolveTvModuleFile("build.gradle.kts")
        assertTrue("Expected TV build.gradle.kts at ${buildFile.absolutePath}", buildFile.isFile)
        val text = buildFile.readText()

        assertTrue("compileSdk must be 36", text.contains("compileSdk = 36"))
        assertTrue("targetSdk must be 36", text.contains("targetSdk = 36"))
        assertTrue("minSdk must be 31", text.contains("minSdk = 31"))
        assertTrue("useLegacyPackaging must be false", text.contains("useLegacyPackaging = false"))
    }

    @Test
    fun `tv manifest declares verified app links and removes ambient permissions`() {
        val manifestFile = resolveTvModuleFile("src/main/AndroidManifest.xml")
        assertTrue("Expected TV AndroidManifest.xml at ${manifestFile.absolutePath}", manifestFile.isFile)
        val text = manifestFile.readText()

        assertTrue("Must enable predictive back", text.contains("android:enableOnBackInvokedCallback=\"true\""))
        assertTrue("Must support RTL", text.contains("android:supportsRtl=\"true\""))
        assertTrue("Must have verified App Links", text.contains("android:autoVerify=\"true\""))
        assertTrue("Must remove CAMERA permission", text.contains("android.permission.CAMERA\" tools:node=\"remove\""))
        assertTrue("Must remove RECORD_AUDIO permission", text.contains("android.permission.RECORD_AUDIO\" tools:node=\"remove\""))
        assertTrue("Must remove AD_ID permission", text.contains("com.google.android.gms.permission.AD_ID\" tools:node=\"remove\""))
    }

    @Test
    fun `aurora tv dark and light color schemes expose distinct high-contrast roles`() {
        assertEquals(Color(0xFF140E33), AuroraNight)
        assertEquals(Color(0xFF1E1648), AuroraNight2)
        assertEquals(Color(0xFF2A215E), AuroraNight3)
        assertEquals(Color(0xFFA68BFF), AuroraGlow)
        assertEquals(Color(0xFFF4F2FB), AuroraPaper)
        assertEquals(Color(0xFFE2DCF6), AuroraMist)
        assertEquals(Color(0xFFD4CBF0), AuroraMist2)
        assertEquals(Color(0xFF6D4AE0), AuroraAccent)
        assertEquals(Color(0xFF22184F), AuroraInk)
        assertEquals(Color(0xFF463D72), AuroraMuted)

        assertEquals(AuroraNight, AuroraTvDarkColorScheme.background)
        assertEquals(AuroraNight2, AuroraTvDarkColorScheme.surface)
        assertEquals(AuroraNight3, AuroraTvDarkColorScheme.surfaceVariant)
        assertEquals(AuroraMist, AuroraTvDarkColorScheme.onSurfaceVariant)
        assertEquals(AuroraAccent, AuroraTvDarkColorScheme.primaryContainer)
        assertEquals(AuroraPaper, AuroraTvDarkColorScheme.onPrimaryContainer)
        assertEquals(AuroraNight2, AuroraTvDarkColorScheme.secondaryContainer)
        assertEquals(AuroraPaper, AuroraTvDarkColorScheme.onSecondaryContainer)
        assertEquals(AuroraErrorDark, AuroraTvDarkColorScheme.error)
        assertEquals(AuroraOnErrorDark, AuroraTvDarkColorScheme.onError)
        assertNotEquals(
            "Dark background must differ from surface",
            AuroraTvDarkColorScheme.background,
            AuroraTvDarkColorScheme.surface,
        )
        assertNotEquals(
            "Dark surfaceVariant must differ from surface for nested input/card contrast",
            AuroraTvDarkColorScheme.surface,
            AuroraTvDarkColorScheme.surfaceVariant,
        )
        assertNotEquals(
            "Dark surfaceVariant must differ from background for companion card contrast",
            AuroraTvDarkColorScheme.background,
            AuroraTvDarkColorScheme.surfaceVariant,
        )
        assertNotEquals(
            "Dark primaryContainer must differ from surface for hero code and verification banners",
            AuroraTvDarkColorScheme.primaryContainer,
            AuroraTvDarkColorScheme.surface,
        )
        assertNotEquals(
            "Dark primaryContainer must differ from surfaceVariant for filled vs empty code slots",
            AuroraTvDarkColorScheme.primaryContainer,
            AuroraTvDarkColorScheme.surfaceVariant,
        )
        assertNotEquals(
            "Dark secondaryContainer must differ from background for App Link status banner contrast",
            AuroraTvDarkColorScheme.secondaryContainer,
            AuroraTvDarkColorScheme.background,
        )

        assertEquals(AuroraPaper, AuroraTvLightColorScheme.background)
        assertEquals(AuroraInk, AuroraTvLightColorScheme.onBackground)
        assertEquals(AuroraMist, AuroraTvLightColorScheme.surface)
        assertEquals(AuroraInk, AuroraTvLightColorScheme.onSurface)
        assertEquals(AuroraMist2, AuroraTvLightColorScheme.surfaceVariant)
        assertEquals(AuroraMuted, AuroraTvLightColorScheme.onSurfaceVariant)
        assertEquals(AuroraAccent, AuroraTvLightColorScheme.primaryContainer)
        assertEquals(AuroraPaper, AuroraTvLightColorScheme.onPrimaryContainer)
        assertEquals(AuroraMist2, AuroraTvLightColorScheme.secondaryContainer)
        assertEquals(AuroraInk, AuroraTvLightColorScheme.onSecondaryContainer)
        assertEquals(AuroraErrorLight, AuroraTvLightColorScheme.error)
        assertEquals(AuroraOnErrorLight, AuroraTvLightColorScheme.onError)
        assertNotEquals(
            "Light background must differ from surface",
            AuroraTvLightColorScheme.background,
            AuroraTvLightColorScheme.surface,
        )
        assertNotEquals(
            "Light surfaceVariant must differ from surface for nested input/card contrast",
            AuroraTvLightColorScheme.surface,
            AuroraTvLightColorScheme.surfaceVariant,
        )
        assertNotEquals(
            "Light surfaceVariant must differ from background for companion card contrast",
            AuroraTvLightColorScheme.background,
            AuroraTvLightColorScheme.surfaceVariant,
        )
        assertNotEquals(
            "Light primaryContainer must differ from surface for hero code and verification banners",
            AuroraTvLightColorScheme.primaryContainer,
            AuroraTvLightColorScheme.surface,
        )
        assertNotEquals(
            "Light primaryContainer must differ from surfaceVariant for filled vs empty code slots",
            AuroraTvLightColorScheme.primaryContainer,
            AuroraTvLightColorScheme.surfaceVariant,
        )
        assertNotEquals(
            "Light secondaryContainer must differ from background for App Link status banner contrast",
            AuroraTvLightColorScheme.secondaryContainer,
            AuroraTvLightColorScheme.background,
        )
    }
}
