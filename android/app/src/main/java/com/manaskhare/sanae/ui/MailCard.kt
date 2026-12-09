package com.manaskhare.sanae.ui

import android.content.Intent
import android.net.Uri
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import org.json.JSONObject

/** One important email as the laptop sorted it: who, a one-line summary, why. Never the mail text. */
data class MailItem(val id: String, val sender: String, val subject: String, val summary: String, val why: String,
                    val link: String) {
    companion object {
        fun of(o: JSONObject) = MailItem(o.optString("id"), o.optString("sender"), o.optString("subject"),
                                         o.optString("summary"), o.optString("why"), o.optString("link"))
    }
}

/** Today's important mail (Today screen): tap to open in Gmail, "Not important" teaches her the sender. */
@Composable
fun MailCard(mail: List<MailItem>, onNotImportant: (MailItem) -> Unit) {
    val context = LocalContext.current
    Column(Modifier.fillMaxWidth().padding(top = 6.dp, bottom = 6.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
        mail.take(3).forEach { m ->
            Column(
                Modifier.fillMaxWidth().clip(RoundedCornerShape(16.dp)).background(Panel)
                    .clickable(enabled = m.link.isNotBlank()) {
                        runCatching { context.startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(m.link))) }
                    }.padding(start = 14.dp, end = 6.dp, top = 12.dp, bottom = 4.dp),
            ) {
                // A blank sender used to leave an empty bold line above the summary
                if (m.sender.isNotBlank()) Text(m.sender, color = Text1, fontWeight = FontWeight.Bold, fontSize = 14.sp,
                                                lineHeight = 18.sp, maxLines = 1, overflow = TextOverflow.Ellipsis,
                                                modifier = Modifier.padding(end = 8.dp))
                Text(m.summary.ifBlank { m.subject }, color = Text1, fontSize = 13.sp, lineHeight = 17.sp, maxLines = 3,
                     overflow = TextOverflow.Ellipsis, modifier = Modifier.padding(top = 2.dp, end = 8.dp))
                Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
                    Text(m.why, color = Text2, fontSize = 11.sp, lineHeight = 14.sp, maxLines = 1,
                         overflow = TextOverflow.Ellipsis, modifier = Modifier.weight(1f))
                    Spacer(Modifier.width(8.dp))
                    Text("Not important", color = Accent0, fontSize = 12.sp, lineHeight = 16.sp, fontWeight = FontWeight.Bold,
                         modifier = Modifier.clip(RoundedCornerShape(50)).clickable { onNotImportant(m) }
                             .padding(horizontal = 8.dp, vertical = 8.dp))
                }
            }
        }
        if (mail.size > 3) Text("and ${mail.size - 3} more on the laptop (Mail tab)", color = Text2, fontSize = 12.sp,
                                modifier = Modifier.padding(start = 4.dp))
    }
}
