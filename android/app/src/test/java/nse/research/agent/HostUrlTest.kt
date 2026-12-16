package nse.research.agent

import nse.research.agent.data.HostUrl
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class HostUrlTest {
    @Test
    fun privateLanUrlNormalizes() {
        assertEquals("http://192.168.1.20:8000", HostUrl.normalize("192.168.1.20:8000"))
        assertEquals("http://127.0.0.1:8000", HostUrl.normalize("http://127.0.0.1:8000/"))
        assertTrue(HostUrl.isPrivateHost("10.0.2.2"))
    }

    @Test
    fun publicHostIsRefused() {
        assertFalse(HostUrl.isPrivateHost("8.8.8.8"))
        try {
            HostUrl.normalize("http://8.8.8.8:8000")
            throw AssertionError("public host should fail")
        } catch (exc: IllegalArgumentException) {
            assertTrue(exc.message!!.contains("Public hosts are refused"))
        }
    }
}
