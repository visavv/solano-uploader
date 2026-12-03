# TikTok developer app: what to fill in

1. Go to **developers.tiktok.com** → Log in with the TikTok account that will own the app (your own is fine)
   → **Manage apps** → **Connect an app**. Owner: your individual account.

2. **App details**
   - App name: `Solano Uploader`
   - Category: `Productivity` (or "Tools", whichever is closest)
   - Description: `Desktop tool for video editors to publish finished short videos to the TikTok accounts they
     manage, on a schedule. The user reviews each post, chooses privacy and interaction settings, and confirms
     before the app publishes through the Content Posting API.`
   - App icon: any 1024×1024 image (I can make one if needed)
   - Terms of Service URL: `https://visavv.github.io/solano-uploader/terms.html`
   - Privacy Policy URL: `https://visavv.github.io/solano-uploader/privacy.html`
   - Platform: **Desktop**, website URL `https://visavv.github.io/solano-uploader/`

3. **Products** → add:
   - **Login Kit**: Desktop redirect URI `http://localhost:3455/callback/`
   - **Content Posting API**: turn on **Direct Post**

4. **Scopes**: `user.info.basic`, `video.publish`, `video.upload`

5. **URL properties** (verify the domain): choose URL prefix `https://visavv.github.io/solano-uploader/`.
   TikTok gives you a small file to download. Tell me its name and I'll put it on the site.

6. **Sandbox**: create a sandbox and add **joshstrifeclips** as a target user. This is for testing before the
   audit; test posts will be private.

7. Copy the **Client key** and **Client secret** into
   `C:\Users\Visa\.secrets\tiktok_solano.txt` (key on line 1, secret on line 2).
   Don't paste them in chat.

**Don't press "Submit for review" yet.** The audit needs a demo video of the app working, which I'll make after the
sandbox test.
