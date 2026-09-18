# session_manager.py - Pyrogram user session for pending request approval
import logging
import asyncio
from pyrogram import Client
from pyrogram.errors import FloodWait, PeerIdInvalid, SessionPasswordNeeded, PhoneCodeExpired, PhoneCodeInvalid
from datetime import datetime
from config import API_ID, API_HASH

logger = logging.getLogger(__name__)


class SessionManager:
    def __init__(self, db):
        self.db = db
        self.client = None
        self._pending_login = {}  # Store temporary login state per admin

    # ─────────────────── MongoDB Session Storage ───────────────────

    def save_session_string(self, session_string: str, user_id: int):
        """Save Pyrogram session string to MongoDB"""
        try:
            self.db.db.sessions.update_one(
                {"type": "pyrogram_session"},
                {
                    "$set": {
                        "session_string": session_string,
                        "saved_by": user_id,
                        "saved_at": datetime.now(),
                    }
                },
                upsert=True,
            )
            logger.info("✅ Session string saved to MongoDB")
        except Exception as e:
            logger.error(f"❌ Failed to save session string: {e}")
            raise

    def get_session_string(self) -> str | None:
        """Get saved session string from MongoDB"""
        try:
            doc = self.db.db.sessions.find_one({"type": "pyrogram_session"})
            if doc:
                return doc.get("session_string")
            return None
        except Exception as e:
            logger.error(f"❌ Failed to get session string: {e}")
            return None

    def delete_session(self):
        """Delete saved session from MongoDB"""
        try:
            self.db.db.sessions.delete_one({"type": "pyrogram_session"})
            logger.info("🗑️ Session string deleted from MongoDB")
        except Exception as e:
            logger.error(f"❌ Failed to delete session: {e}")

    # ─────────────────── Pyrogram Client ───────────────────

    async def get_client(self) -> Client | None:
        """Get an active Pyrogram client using saved session"""
        session_string = self.get_session_string()
        if not session_string:
            return None

        try:
            client = Client(
                name="xmenmange_bot",
                api_id=API_ID,
                api_hash=API_HASH,
                session_string=session_string,
                in_memory=True,
                no_updates=True,
            )
            await client.start()
            logger.info("✅ Pyrogram client started successfully")

            # Populate peer cache — without this, in-memory clients can't
            # resolve ANY channel IDs because their cache starts empty.
            # get_dialogs() loads all chats/channels the user has joined.
            try:
                dialog_count = 0
                async for _ in client.get_dialogs():
                    dialog_count += 1
                logger.info(f"✅ Peer cache loaded — {dialog_count} dialogs found")
            except Exception as e:
                logger.warning(f"⚠️ Could not fully load dialogs (peer cache may be partial): {e}")

            return client
        except Exception as e:
            logger.error(f"❌ Failed to start Pyrogram client: {e}")
            return None

    # ─────────────────── Session Generation (Interactive) ───────────────────

    async def _cleanup_pending_login(self, admin_id: int):
        """Safely clean up any pending login state for an admin."""
        if admin_id in self._pending_login:
            client = self._pending_login[admin_id].get("client")
            if client:
                for method in (client.stop, client.disconnect):
                    try:
                        await method()
                        break
                    except Exception:
                        pass
            del self._pending_login[admin_id]

    async def start_login(self, admin_id: int, phone_number: str):
        """Start login process — send OTP to phone"""
        try:
            # Clean up any existing pending login
            await self._cleanup_pending_login(admin_id)

            client = Client(
                name="xmenmange_login_temp",
                api_id=API_ID,
                api_hash=API_HASH,
                in_memory=True,
                no_updates=True,
            )
            await client.connect()

            sent_code = await client.send_code(phone_number)

            # Store temporary state
            self._pending_login[admin_id] = {
                "client": client,
                "phone": phone_number,
                "phone_code_hash": sent_code.phone_code_hash,
            }

            logger.info(f"📱 OTP sent to {phone_number} for admin {admin_id}")
            return True, "OTP sent successfully"

        except Exception as e:
            logger.error(f"❌ Login start error: {e}")
            return False, str(e)

    async def complete_login(self, admin_id: int, otp_code: str, password: str = None):
        """Complete login with OTP (and optional 2FA password)"""
        login_state = self._pending_login.get(admin_id)
        if not login_state:
            return False, "No pending login found. Start with /login first."

        client = login_state["client"]
        phone = login_state["phone"]
        phone_code_hash = login_state["phone_code_hash"]

        # Guard: if the client connection was dropped (idle timeout, network issue, etc.)
        # the underlying session is already dead — clean up and ask user to restart.
        try:
            if not client.is_connected:
                logger.warning(f"⚠️ Login client for admin {admin_id} is no longer connected. Cleaning up.")
                await self._cleanup_pending_login(admin_id)
                return False, "Session expired — please run /login again to get a fresh OTP."
        except Exception:
            # is_connected itself may raise if client is in a bad state
            await self._cleanup_pending_login(admin_id)
            return False, "Session expired — please run /login again to get a fresh OTP."

        try:
            # Try signing in with OTP
            try:
                await client.sign_in(
                    phone_number=phone,
                    phone_code_hash=phone_code_hash,
                    phone_code=otp_code,
                )
            except PhoneCodeExpired:
                logger.warning(f"⚠️ OTP expired for admin {admin_id}")
                await self._cleanup_pending_login(admin_id)
                return False, "OTP_EXPIRED"
            except PhoneCodeInvalid:
                logger.warning(f"⚠️ Invalid OTP entered by admin {admin_id}")
                await self._cleanup_pending_login(admin_id)
                return False, "OTP_INVALID"
            except SessionPasswordNeeded:
                if not password:
                    return False, "2FA_REQUIRED"
                await client.check_password(password)
            except Exception as e:
                error_str = str(e)
                error_upper = error_str.upper()
                # Detect a terminated/disconnected client mid-flow
                if "TERMINATED" in error_upper or "NOT CONNECTED" in error_upper:
                    logger.warning(f"⚠️ Client terminated mid-login for admin {admin_id}: {e}")
                    await self._cleanup_pending_login(admin_id)
                    return False, "Session expired — please run /login again to get a fresh OTP."
                if "PHONE_CODE_EXPIRED" in error_upper:
                    await self._cleanup_pending_login(admin_id)
                    return False, "OTP_EXPIRED"
                if "PHONE_CODE_INVALID" in error_upper:
                    await self._cleanup_pending_login(admin_id)
                    return False, "OTP_INVALID"
                if "PASSWORD_REQUIRED" in error_upper or "TWO" in error_upper:
                    if not password:
                        return False, "2FA_REQUIRED"
                    await client.check_password(password)
                else:
                    raise

            # Export session string
            session_string = await client.export_session_string()

            # Save to MongoDB
            self.save_session_string(session_string, admin_id)

            # Cleanup
            await self._cleanup_pending_login(admin_id)

            logger.info(f"✅ Session created and saved for admin {admin_id}")
            return True, "Session saved successfully!"

        except Exception as e:
            logger.error(f"❌ Login completion error: {e}")
            # Cleanup on failure
            await self._cleanup_pending_login(admin_id)
            return False, str(e)

    # ─────────────────── Pending Request Approval ───────────────────

    async def approve_pending_requests(self, channel_id, client=None) -> dict:
        """Approve all pending join requests for a channel using user session.
        Optionally accepts an already-started client to avoid reconnecting per channel.
        """
        _own_client = client is None  # did WE create the client?
        if client is None:
            client = await self.get_client()
        if not client:
            return {
                "success": False,
                "error": "No user session found. Use /login to create a session first.",
                "approved": 0,
                "failed": 0,
                "total": 0,
            }

        try:
            chat_id = int(channel_id)
            approved = 0
            failed = 0
            total = 0

            # Resolve peer first — Pyrogram needs to "know" the chat before
            # it can fetch join requests. Without this get_chat() call,
            # any channel the session account hasn't interacted with will
            # throw PeerIdInvalid even if the ID is correct.
            try:
                await client.get_chat(chat_id)
            except PeerIdInvalid:
                logger.warning(f"⚠️ Cannot resolve chat {chat_id} — session account is not a member. Skipping.")
                return {
                    "success": False,
                    "error": f"Session account is not a member of chat {chat_id}. Join this channel/group with your user account first.",
                    "approved": 0,
                    "failed": 0,
                    "total": 0,
                }
            except Exception as resolve_err:
                logger.warning(f"⚠️ Could not resolve chat {chat_id}: {resolve_err}. Skipping.")
                return {
                    "success": False,
                    "error": str(resolve_err),
                    "approved": 0,
                    "failed": 0,
                    "total": 0,
                }

            logger.info(f"🔄 Fetching pending join requests for chat {chat_id}")

            async for request in client.get_chat_join_requests(chat_id):
                total += 1
                try:
                    await client.approve_chat_join_request(chat_id, request.user.id)
                    approved += 1
                    logger.info(
                        f"✅ Approved: {request.user.first_name} "
                        f"(ID: {request.user.id}) → Chat {chat_id}"
                    )
                    # Rate limit protection — small delay every 10 approvals
                    if approved % 10 == 0:
                        await asyncio.sleep(1)

                except FloodWait as fw:
                    logger.warning(f"⚠️ FloodWait {fw.value}s — sleeping...")
                    await asyncio.sleep(fw.value + 1)
                    try:
                        await client.approve_chat_join_request(chat_id, request.user.id)
                        approved += 1
                    except Exception as retry_err:
                        failed += 1
                        logger.error(f"❌ Retry failed for {request.user.id}: {retry_err}")

                except Exception as e:
                    failed += 1
                    logger.error(f"❌ Failed to approve {request.user.id}: {e}")

            logger.info(f"✅ Done — Total: {total}, Approved: {approved}, Failed: {failed}")

        except PeerIdInvalid:
            logger.error(f"❌ PeerIdInvalid for chat {chat_id} — user account may not be a member")
            if _own_client:
                try:
                    await client.stop()
                except:
                    pass
            return {
                "success": False,
                "error": "Invalid channel ID or user account is not a member of this channel. Join the channel with your user account first.",
                "approved": 0,
                "failed": 0,
                "total": 0,
            }
        except Exception as e:
            logger.error(f"❌ Pending request approval error: {e}")
            if _own_client:
                try:
                    await client.stop()
                except:
                    pass
            return {
                "success": False,
                "error": str(e),
                "approved": 0,
                "failed": 0,
                "total": 0,
            }

        if _own_client:
            try:
                await client.stop()
            except:
                pass

        return {
            "success": True,
            "total": total,
            "approved": approved,
            "failed": failed,
        }

    async def approve_all_channels_pending(self) -> dict:
        """Approve pending requests across ALL registered channels using ONE shared client"""
        channels = self.db.get_registered_channels()
        if not channels:
            return {"success": False, "error": "No channels registered."}

        # Start a single client once and reuse across all channels
        client = await self.get_client()
        if not client:
            return {"success": False, "error": "No user session found. Use /login to create a session first."}

        results = {}
        total_approved = 0
        total_failed = 0

        try:
            for channel in channels:
                channel_id = channel[0]
                channel_name = channel[1] or "Unknown"

                result = await self.approve_pending_requests(channel_id, client=client)
                results[channel_id] = {
                    "name": channel_name,
                    **result,
                }
                total_approved += result.get("approved", 0)
                total_failed += result.get("failed", 0)
        finally:
            try:
                await client.stop()
            except:
                pass

        return {
            "success": True,
            "channels": results,
            "total_approved": total_approved,
            "total_failed": total_failed,
        }
