# forward.py - Message forwarding functionality between channels with word replacement
import logging
import re
from telegram import Update
from telegram.ext import ContextTypes
import asyncio
import time
from datetime import datetime
import html

logger = logging.getLogger(__name__)

class MessageForwarder:
    def __init__(self, db, log_channel_id=None):
        self.db = db
        self.active_tasks = {}  # Store active forwarding tasks
        self.stop_flags = {}    # Store stop flags for each task
        self.log_channel_id = log_channel_id  # Use existing log channel
        self.processing_messages = set()  # Track messages currently being processed
    
    def parse_message_link(self, link: str):
        """Parse Telegram message link to extract chat ID and message ID"""
        try:
            # Remove any extra spaces
            link = link.strip()
            
            # Pattern for Telegram message links
            # Supports multiple formats:
            # https://t.me/c/chat_id/message_id (private channels)
            # https://t.me/username/message_id (public channels/groups)
            # https://t.me/c/1234567890/12345
            
            # Try private channel format first
            pattern = r'https?://t\.me/c/(\d+)/(\d+)'
            match = re.search(pattern, link)
            
            if match:
                chat_id = int(match.group(1))
                message_id = int(match.group(2))
                
                # Convert to negative chat ID for channels
                if chat_id > 0:
                    chat_id = f"-100{chat_id}"
                else:
                    chat_id = str(chat_id)
                    
                return chat_id, message_id
            
            # Try public channel format
            pattern2 = r'https?://t\.me/([a-zA-Z0-9_]+)/(\d+)'
            match2 = re.search(pattern2, link)
            if match2:
                username = match2.group(1)
                message_id = int(match2.group(2))
                return f"@{username}", message_id
            
            return None, None
            
        except Exception as e:
            logger.error(f"Error parsing message link: {e}")
            return None, None
    
    def parse_word_replacements(self, text_lines):
        """Parse word replacements from text lines"""
        replacements = {}
        
        for line in text_lines:
            line = line.strip()
            if line and not line.startswith('http') and not line.startswith('-100') and not line.startswith('@'):
                # Check if line contains word replacement
                # Handle both single and double quotes
                if "'" in line or '"' in line:
                    # Try to extract words with different quote styles
                    # Match any text between quotes
                    matches = re.findall(r"['\"]([^'\"]+)['\"]", line)
                    if len(matches) >= 2:
                        old_word = matches[0].strip()
                        new_word = matches[1].strip()
                        if old_word and new_word:
                            replacements[old_word] = new_word
                            logger.info(f"Word replacement added: '{old_word}' -> '{new_word}'")
        
        return replacements
    
    def apply_word_replacements(self, text, replacements):
        """Apply word replacements to text"""
        if not text or not replacements:
            return text
        
        for old_word, new_word in replacements.items():
            # Replace all occurrences (case-sensitive)
            if old_word in text:
                text = text.replace(old_word, new_word)
                logger.debug(f"Replaced '{old_word}' with '{new_word}'")
        
        return text
    
    def remove_hidden_links(self, text):
        """Remove hidden links from text"""
        if not text:
            return text
        
        # Pattern to match hidden links like [text](hidden_link)
        hidden_link_pattern = r'\[([^\]]+)\]\([^)]+\)'
        
        # Replace with just the visible text
        cleaned_text = re.sub(hidden_link_pattern, r'\1', text)
        
        # Also remove markdown formatting
        cleaned_text = cleaned_text.replace('**', '').replace('__', '')
        
        return cleaned_text
    
    def clean_message_content(self, text, replacements):
        """Clean message content by removing hidden links and applying replacements"""
        if not text:
            return text
        
        # Step 1: Always remove hidden links
        cleaned = self.remove_hidden_links(text)
        
        # Step 2: Apply word replacements if any
        if replacements:
            cleaned = self.apply_word_replacements(cleaned, replacements)
        
        return cleaned
    
    async def forward_messages_range(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Forward a range of messages from one channel to another with word replacement"""
        try:
            # Check if message is a reply to the instruction message
            if not update.message.reply_to_message:
                help_text = """
📤 <b>Forward Messages Usage:</b>

<b>1. Send message in this format:</b>
<pre>
https://t.me/c/3586558422/1641
https://t.me/c/3586558422/26787
-1003586558422
'old word' 'new word'
'another' 'replacement'
</pre>

<b>2. Reply to that message with</b> <code>/forward</code>

<b>📋 Format Explained:</b>
• <b>Line 1:</b> Start message link
• <b>Line 2:</b> End message link  
• <b>Line 3:</b> Target channel ID
• <b>Line 4+:</b> Word replacements (optional)

<b>📝 Example:</b>
<pre>
https://t.me/c/3586558422/1641
https://t.me/c/3586558422/26787
-1003586558422
'channel' 'group'
'old' 'new'
</pre>

<b>⚠️ Important Features:</b>
✅ No message limit
✅ Word replacement
✅ Hidden link removal
✅ Multiple tasks at once  
✅ Auto rate limiting
✅ Stop with <code>/stop</code>
✅ Real-time progress
✅ Clean interface
"""
                await update.message.reply_text(help_text, parse_mode='HTML')
                return
            
            # Get the instruction message
            instruction_msg = update.message.reply_to_message
            instruction_text = instruction_msg.text
            
            if not instruction_text:
                await update.message.reply_text("❌ Please provide instructions in text format.")
                return
            
            # Parse the instruction text
            lines = instruction_text.strip().split('\n')
            if len(lines) < 3:
                await update.message.reply_text("❌ Invalid format. Need at least 3 lines.")
                return
            
            start_link = lines[0].strip()
            end_link = lines[1].strip()
            target_chat_id = lines[2].strip()
            
            # Parse start and end message links
            source_chat_id, start_message_id = self.parse_message_link(start_link)
            _, end_message_id = self.parse_message_link(end_link)
            
            if not source_chat_id or not start_message_id or not end_message_id:
                await update.message.reply_text("❌ Invalid message links format.")
                return
            
            # Validate target chat ID
            try:
                # Check if target is username or ID
                if target_chat_id.startswith('@'):
                    target_chat_id = target_chat_id
                elif target_chat_id.startswith('-100'):
                    target_chat_id = int(target_chat_id)
                else:
                    # Try to convert to int if it's a regular chat ID
                    target_chat_id = int(target_chat_id)
            except ValueError:
                await update.message.reply_text("❌ Invalid target chat ID. Use format: -100123456789 or @username")
                return
            
            # Check if start message ID is less than end message ID
            if start_message_id > end_message_id:
                await update.message.reply_text("❌ Start message ID must be less than end message ID.")
                return
            
            # Parse word replacements from remaining lines
            replacements = self.parse_word_replacements(lines[3:])
            
            # Calculate total messages to forward
            total_messages = end_message_id - start_message_id + 1
            
            # Generate task ID
            task_id = f"task_{update.effective_user.id}_{int(time.time())}"
            
            # Prepare single comprehensive message
            task_info = f"""
🎯 <b>Forwarding Task Started</b>

<b>🆔 Task ID:</b> <code>{task_id}</code>
<b>📊 Messages:</b> {total_messages:,}
<b>📤 Source:</b> {source_chat_id}
<b>📥 Target:</b> {target_chat_id}
<b>🔤 Replacements:</b> {len(replacements)}
<b>⏰ Started:</b> {datetime.now().strftime('%H:%M:%S')}
<b>🛑 Stop:</b> <code>/stop {task_id}</code>

"""
            
            if replacements:
                replacements_text = "\n".join([f"• '<code>{html.escape(old)}</code>' → '<code>{html.escape(new)}</code>'" 
                                             for old, new in replacements.items()])
                task_info += f"\n<b>🔄 Word Replacements:</b>\n{replacements_text}\n"
            
            task_info += f"""
<b>⚡ Features:</b>
• Runs in background
• Other commands work
• Multiple tasks possible
• Hidden links removed
• Word replacements applied
• Real-time progress

<b>📈 Progress will update below...</b>
"""
            
            # Send single comprehensive message
            status_msg = await update.message.reply_text(task_info, parse_mode='HTML')
            
            # Start forwarding task in background
            asyncio.create_task(
                self._forward_task(
                    task_id, update, context, 
                    source_chat_id, target_chat_id,
                    start_message_id, end_message_id,
                    total_messages, replacements,
                    status_msg.message_id
                )
            )
            
        except Exception as e:
            logger.error(f"Error in forward_messages_range: {e}")
            await update.message.reply_text(f"❌ Error: {str(e)[:100]}")
    
    async def _forward_task(self, task_id, update, context, source_chat_id, target_chat_id,
                           start_message_id, end_message_id, total_messages, replacements, status_msg_id):
        """Background task for forwarding messages"""
        user_id = update.effective_user.id
        chat_id = update.effective_chat.id
        
        # Initialize task tracking
        self.active_tasks[task_id] = {
            'user_id': user_id,
            'chat_id': chat_id,
            'status_msg_id': status_msg_id,
            'start_time': time.time(),
            'last_update': time.time(),
            'successful': 0,
            'failed': 0,
            'running': True,
            'replacements': len(replacements),
            'temp_messages': []  # Store temp message IDs for cleanup
        }
        self.stop_flags[task_id] = False
        
        successful = 0
        failed = 0
        last_status_update = time.time()
        
        # Rate limiting parameters
        delay_between_messages = 4.0  # Initial delay
        min_delay = 2.0
        max_delay = 10.0
        
        # Check if log channel is available for processing
        temp_chat_id = self.log_channel_id
        # ALWAYS force processing to ensure cleaning
        force_processing = True
        
        for i in range(total_messages):
            # Check if stop requested
            if self.stop_flags.get(task_id, False):
                await self._send_task_status(context, chat_id, status_msg_id, task_id, 
                                           total_messages, successful, failed, "Stopped")
                break
            
            current_message_id = start_message_id + i
            
            try:
                # Create unique identifier for this message to prevent duplicate processing
                message_key = f"{source_chat_id}_{current_message_id}_{task_id}"
                
                if message_key in self.processing_messages:
                    logger.info(f"Message {current_message_id} already being processed, skipping")
                    await asyncio.sleep(1)
                    continue
                
                self.processing_messages.add(message_key)
                
                # Track if we need to use log channel processing
                need_processing = force_processing
                temp_msg_id = None
                temp_forwarded_msg = None
                
                if need_processing and temp_chat_id:
                    try:
                        # Forward message to log channel temporarily for processing
                        temp_forwarded_msg = await context.bot.forward_message(
                            chat_id=temp_chat_id,
                            from_chat_id=source_chat_id,
                            message_id=current_message_id,
                            disable_notification=True
                        )
                        
                        temp_msg_id = temp_forwarded_msg.message_id
                        self.active_tasks[task_id]['temp_messages'].append(temp_msg_id)
                        
                        # Process the message through send_modified_message function
                        await self._send_modified_message(
                            context, temp_forwarded_msg, target_chat_id, replacements, source_chat_id
                        )
                        
                        successful += 1
                        self.active_tasks[task_id]['successful'] = successful
                        
                    except Exception as temp_error:
                        logger.warning(f"Failed to process with log channel for message {current_message_id}: {temp_error}")
                        # Fallback to direct copy WITH cleaning
                        try:
                            await self._send_with_basic_cleaning(
                                context, source_chat_id, current_message_id, target_chat_id, replacements
                            )
                            successful += 1
                            self.active_tasks[task_id]['successful'] = successful
                        except Exception as fallback_error:
                            logger.error(f"Fallback also failed for message {current_message_id}: {fallback_error}")
                            failed += 1
                            self.active_tasks[task_id]['failed'] = failed
                else:
                    # No log channel available, use direct copy WITH cleaning
                    try:
                        await self._send_with_basic_cleaning(
                            context, source_chat_id, current_message_id, target_chat_id, replacements
                        )
                        successful += 1
                        self.active_tasks[task_id]['successful'] = successful
                    except Exception as copy_error:
                        logger.error(f"Failed to copy message {current_message_id}: {copy_error}")
                        failed += 1
                        self.active_tasks[task_id]['failed'] = failed
                        continue
                
                # Clean up temp message immediately after processing
                if temp_msg_id and temp_chat_id:
                    try:
                        await context.bot.delete_message(
                            chat_id=temp_chat_id,
                            message_id=temp_msg_id
                        )
                        # Remove from temp messages list
                        if temp_msg_id in self.active_tasks[task_id]['temp_messages']:
                            self.active_tasks[task_id]['temp_messages'].remove(temp_msg_id)
                    except Exception as delete_error:
                        logger.debug(f"Failed to delete temp message {temp_msg_id}: {delete_error}")
                
                # Remove from processing set
                self.processing_messages.remove(message_key)
                
                # Rate limiting
                await asyncio.sleep(delay_between_messages)
                
                # Dynamic delay adjustment
                if time.time() - last_status_update > 30:  # Reduce delay if no recent errors
                    delay_between_messages = max(min_delay, delay_between_messages * 0.9)
                
            except Exception as e:
                failed += 1
                self.active_tasks[task_id]['failed'] = failed
                error_msg = str(e).lower()
                
                # Remove from processing set in case of error
                message_key = f"{source_chat_id}_{start_message_id + i}_{task_id}"
                if message_key in self.processing_messages:
                    self.processing_messages.remove(message_key)
                
                # Handle rate limits
                if "flood" in error_msg or "429" in error_msg or "too many" in error_msg:
                    delay_between_messages = min(max_delay, delay_between_messages * 2.0)
                    
                    # Extract wait time
                    wait_match = re.search(r'retry in (\d+)', error_msg)
                    wait_time = int(wait_match.group(1)) if wait_match else 10
                    
                    logger.warning(f"Task {task_id}: Rate limited, waiting {wait_time}s")
                    await asyncio.sleep(wait_time)
                
                elif "message not found" in error_msg or "chat not found" in error_msg:
                    logger.debug(f"Task {task_id}: Message {current_message_id} not found or chat not accessible")
                    await asyncio.sleep(1)
                elif "forbidden" in error_msg or "can't send messages to bots" in error_msg:
                    logger.warning(f"Task {task_id}: Bot doesn't have permission to access chat/message")
                    await asyncio.sleep(2)
                else:
                    logger.warning(f"Task {task_id}: Error {error_msg[:100]}")
                    await asyncio.sleep(2)
            
            # Update status every 10 messages or every 30 seconds
            current_time = time.time()
            if (successful + failed) % 10 == 0 or current_time - last_status_update > 30:
                await self._update_task_status(context, chat_id, status_msg_id, task_id,
                                             total_messages, successful, failed)
                last_status_update = current_time
        
        # Final cleanup of any remaining temp messages
        if temp_chat_id and task_id in self.active_tasks:
            temp_messages = self.active_tasks[task_id].get('temp_messages', [])
            if temp_messages:
                await self._cleanup_temp_messages(context, temp_chat_id, temp_messages)
                logger.info(f"Cleaned up {len(temp_messages)} remaining temp messages for task {task_id}")
        
        # Task completed
        if task_id in self.active_tasks:
            self.active_tasks[task_id]['running'] = False
        
        await self._send_final_status(context, chat_id, status_msg_id, task_id,
                                    total_messages, successful, failed)
        
        # Clean up task tracking
        if task_id in self.active_tasks:
            del self.active_tasks[task_id]
        if task_id in self.stop_flags:
            del self.stop_flags[task_id]
    
    async def _send_with_basic_cleaning(self, context, source_chat_id, message_id, target_chat_id, replacements):
        """Send message with basic cleaning when log channel is not available"""
        try:
            # First, get the message to check its content
            original_msg = await context.bot.get_message(
                chat_id=source_chat_id,
                message_id=message_id
            )
            
            # Check if message has text/caption
            has_text = original_msg.text or original_msg.caption
            
            # ALWAYS apply cleaning when there are replacements OR for any text message
            if has_text or replacements:
                # Get text and caption
                original_text = original_msg.text or ""
                original_caption = original_msg.caption or ""
                
                # ALWAYS apply cleaning - no conditional check
                cleaned_text = self.clean_message_content(original_text, replacements) if original_text else None
                cleaned_caption = self.clean_message_content(original_caption, replacements) if original_caption else None
                
                # Use cleaned text/caption if available, otherwise use original
                final_text = cleaned_text or original_text
                final_caption = cleaned_caption or original_caption
                
                # Ensure hidden links are removed even if no replacements
                if final_text and not replacements:
                    final_text = self.remove_hidden_links(final_text)
                if final_caption and not replacements:
                    final_caption = self.remove_hidden_links(final_caption)
                
                # Send based on message type
                if original_msg.photo:
                    await context.bot.send_photo(
                        chat_id=target_chat_id,
                        photo=original_msg.photo[-1].file_id,
                        caption=final_caption,
                        disable_notification=True
                    )
                elif original_msg.video:
                    await context.bot.send_video(
                        chat_id=target_chat_id,
                        video=original_msg.video.file_id,
                        caption=final_caption,
                        disable_notification=True
                    )
                elif original_msg.document:
                    await context.bot.send_document(
                        chat_id=target_chat_id,
                        document=original_msg.document.file_id,
                        caption=final_caption,
                        disable_notification=True
                    )
                elif original_msg.audio:
                    await context.bot.send_audio(
                        chat_id=target_chat_id,
                        audio=original_msg.audio.file_id,
                        caption=final_caption,
                        disable_notification=True
                    )
                elif original_msg.voice:
                    await context.bot.send_voice(
                        chat_id=target_chat_id,
                        voice=original_msg.voice.file_id,
                        caption=final_caption,
                        disable_notification=True
                    )
                elif original_msg.sticker:
                    await context.bot.send_sticker(
                        chat_id=target_chat_id,
                        sticker=original_msg.sticker.file_id,
                        disable_notification=True
                    )
                elif original_msg.animation:
                    await context.bot.send_animation(
                        chat_id=target_chat_id,
                        animation=original_msg.animation.file_id,
                        caption=final_caption,
                        disable_notification=True
                    )
                elif original_msg.text:
                    # Text message
                    await context.bot.send_message(
                        chat_id=target_chat_id,
                        text=final_text,
                        disable_notification=True
                    )
                else:
                    # Other message types with caption
                    if original_caption:
                        # For media with caption, resend with cleaned caption
                        if original_msg.photo:
                            await context.bot.send_photo(
                                chat_id=target_chat_id,
                                photo=original_msg.photo[-1].file_id,
                                caption=final_caption,
                                disable_notification=True
                            )
                        elif original_msg.video:
                            await context.bot.send_video(
                                chat_id=target_chat_id,
                                video=original_msg.video.file_id,
                                caption=final_caption,
                                disable_notification=True
                            )
                        elif original_msg.document:
                            await context.bot.send_document(
                                chat_id=target_chat_id,
                                document=original_msg.document.file_id,
                                caption=final_caption,
                                disable_notification=True
                            )
                        elif original_msg.audio:
                            await context.bot.send_audio(
                                chat_id=target_chat_id,
                                audio=original_msg.audio.file_id,
                                caption=final_caption,
                                disable_notification=True
                            )
                        elif original_msg.animation:
                            await context.bot.send_animation(
                                chat_id=target_chat_id,
                                animation=original_msg.animation.file_id,
                                caption=final_caption,
                                disable_notification=True
                            )
                        else:
                            # Fallback to copy
                            await context.bot.copy_message(
                                chat_id=target_chat_id,
                                from_chat_id=source_chat_id,
                                message_id=message_id,
                                disable_notification=True
                            )
                    else:
                        # No text/caption to process, copy directly
                        await context.bot.copy_message(
                            chat_id=target_chat_id,
                            from_chat_id=source_chat_id,
                            message_id=message_id,
                            disable_notification=True
                        )
            else:
                # No text/caption to process, copy directly
                await context.bot.copy_message(
                    chat_id=target_chat_id,
                    from_chat_id=source_chat_id,
                    message_id=message_id,
                    disable_notification=True
                )
                
        except Exception as e:
            logger.error(f"Error in _send_with_basic_cleaning: {e}")
            # Fallback to simple copy
            try:
                await context.bot.copy_message(
                    chat_id=target_chat_id,
                    from_chat_id=source_chat_id,
                    message_id=message_id,
                    disable_notification=True
                )
            except Exception as copy_error:
                logger.error(f"Fallback copy also failed: {copy_error}")
    
    async def _send_modified_message(self, context, temp_msg, target_chat_id, replacements, source_chat_id=None):
        """Send modified message with replacements and hidden links removed"""
        try:
            # Get original text/caption
            original_text = temp_msg.text
            original_caption = temp_msg.caption
            
            # Clean text if exists
            modified_text = None
            if original_text:
                modified_text = self.clean_message_content(original_text, replacements)
            
            # Clean caption if exists
            modified_caption = None
            if original_caption:
                modified_caption = self.clean_message_content(original_caption, replacements)
            
            # Check if changes were made
            text_changed = (modified_text is not None and modified_text != original_text)
            caption_changed = (modified_caption is not None and modified_caption != original_caption)
            
            # Send based on message type
            if temp_msg.photo:
                await context.bot.send_photo(
                    chat_id=target_chat_id,
                    photo=temp_msg.photo[-1].file_id,
                    caption=modified_caption if caption_changed else original_caption,
                    disable_notification=True
                )
            elif temp_msg.video:
                await context.bot.send_video(
                    chat_id=target_chat_id,
                    video=temp_msg.video.file_id,
                    caption=modified_caption if caption_changed else original_caption,
                    disable_notification=True
                )
            elif temp_msg.document:
                await context.bot.send_document(
                    chat_id=target_chat_id,
                    document=temp_msg.document.file_id,
                    caption=modified_caption if caption_changed else original_caption,
                    disable_notification=True
                )
            elif temp_msg.audio:
                await context.bot.send_audio(
                    chat_id=target_chat_id,
                    audio=temp_msg.audio.file_id,
                    caption=modified_caption if caption_changed else original_caption,
                    disable_notification=True
                )
            elif temp_msg.voice:
                await context.bot.send_voice(
                    chat_id=target_chat_id,
                    voice=temp_msg.voice.file_id,
                    caption=modified_caption if caption_changed else original_caption,
                    disable_notification=True
                )
            elif temp_msg.sticker:
                await context.bot.send_sticker(
                    chat_id=target_chat_id,
                    sticker=temp_msg.sticker.file_id,
                    disable_notification=True
                )
            elif temp_msg.animation:
                await context.bot.send_animation(
                    chat_id=target_chat_id,
                    animation=temp_msg.animation.file_id,
                    caption=modified_caption if caption_changed else original_caption,
                    disable_notification=True
                )
            elif temp_msg.text:
                # Text message with changes or hidden links
                final_text = modified_text if text_changed else self.remove_hidden_links(original_text)
                await context.bot.send_message(
                    chat_id=target_chat_id,
                    text=final_text,
                    disable_notification=True
                )
            else:
                # No changes needed, but still need to send
                # This handles media without captions or text without changes
                if temp_msg.text:
                    await context.bot.send_message(
                        chat_id=target_chat_id,
                        text=original_text,
                        disable_notification=True
                    )
                else:
                    # For media without caption, copy directly from original source
                    if source_chat_id:
                        await context.bot.copy_message(
                            chat_id=target_chat_id,
                            from_chat_id=source_chat_id,
                            message_id=temp_msg.message_id if hasattr(temp_msg, 'forward_from_message_id') else None,
                            disable_notification=True
                        )
                    else:
                        # Fallback
                        await context.bot.copy_message(
                            chat_id=target_chat_id,
                            from_chat_id=temp_msg.chat.id,
                            message_id=temp_msg.message_id,
                            disable_notification=True
                        )
                    
        except Exception as e:
            logger.error(f"Error in _send_modified_message: {e}")
            raise
    
    async def _cleanup_temp_messages(self, context, temp_chat_id, message_ids):
        """Clean up temporary messages"""
        for msg_id in message_ids:
            try:
                await context.bot.delete_message(
                    chat_id=temp_chat_id,
                    message_id=msg_id
                )
                await asyncio.sleep(0.1)  # Small delay to avoid rate limits
            except Exception as e:
                logger.debug(f"Failed to delete temp message {msg_id}: {e}")
    
    async def _update_task_status(self, context, chat_id, status_msg_id, task_id,
                                total_messages, successful, failed):
        """Update task status message"""
        processed = successful + failed
        progress_percent = (processed / total_messages * 100) if total_messages > 0 else 0
        
        elapsed = time.time() - self.active_tasks[task_id]['start_time']
        minutes = int(elapsed // 60)
        seconds = int(elapsed % 60)
        
        status_text = f"""
🔄 <b>Forwarding Task Progress</b>

<b>🆔 Task ID:</b> <code>{task_id}</code>
<b>📊 Progress:</b> {processed:,}/{total_messages:,} ({progress_percent:.1f}%)
<b>✅ Successful:</b> {successful:,}
<b>❌ Failed:</b> {failed:,}
<b>⏱️ Time Elapsed:</b> {minutes}m {seconds}s
<b>⚡ Speed:</b> {(successful/elapsed*60):.1f} msg/min

<b>🛑 Stop Command:</b> <code>/stop {task_id}</code>
"""
        
        try:
            await context.bot.edit_message_text(
                chat_id=chat_id,
                message_id=status_msg_id,
                text=status_text,
                parse_mode='HTML'
            )
        except Exception as e:
            logger.debug(f"Failed to update status message: {e}")
    
    async def _send_task_status(self, context, chat_id, status_msg_id, task_id,
                              total_messages, successful, failed, status):
        """Send final task status"""
        processed = successful + failed
        
        status_text = f"""
🛑 <b>Task Stopped</b>

<b>🆔 Task ID:</b> <code>{task_id}</code>
<b>📊 Status:</b> {status}
<b>📈 Processed:</b> {processed:,}/{total_messages:,}
<b>✅ Successful:</b> {successful:,}
<b>❌ Failed:</b> {failed:,}
<b>🎯 Completion:</b> {(processed/total_messages*100):.1f}%
"""
        
        try:
            await context.bot.edit_message_text(
                chat_id=chat_id,
                message_id=status_msg_id,
                text=status_text,
                parse_mode='HTML'
            )
        except:
            pass
    
    async def _send_final_status(self, context, chat_id, status_msg_id, task_id,
                               total_messages, successful, failed):
        """Send final completion status"""
        elapsed_time = time.time() - self.active_tasks.get(task_id, {}).get('start_time', time.time())
        minutes = int(elapsed_time // 60)
        seconds = int(elapsed_time % 60)
        hours = int(minutes // 60)
        minutes = minutes % 60
        
        time_str = f"{hours}h {minutes}m {seconds}s" if hours > 0 else f"{minutes}m {seconds}s"
        
        status_text = f"""
✅ <b>Task Completed Successfully</b>

<b>🆔 Task ID:</b> <code>{task_id}</code>
<b>📊 Total Messages:</b> {total_messages:,}
<b>✅ Successful:</b> {successful:,}
<b>❌ Failed:</b> {failed:,}
<b>📈 Success Rate:</b> {(successful/total_messages*100):.1f}%
<b>⏱️ Time Taken:</b> {time_str}
<b>⚡ Average Speed:</b> {(successful/elapsed_time*60):.1f} messages/minute

<b>🎯 Task Summary:</b>
• Messages forwarded: {successful:,}
• Failures: {failed:,} 
• Hidden links removed: ✅
• Word replacements applied: {self.active_tasks.get(task_id, {}).get('replacements', 0)}
"""
        
        try:
            await context.bot.edit_message_text(
                chat_id=chat_id,
                message_id=status_msg_id,
                text=status_text,
                parse_mode='HTML'
            )
        except:
            pass
    
    async def stop_forwarding(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Stop a specific forwarding task"""
        user_id = update.effective_user.id
        
        # Check if task ID provided
        if not context.args:
            # Show user's active tasks
            user_tasks = {tid: data for tid, data in self.active_tasks.items() 
                         if data['user_id'] == user_id and data['running']}
            
            if not user_tasks:
                await update.message.reply_text("❌ No active forwarding tasks found.")
                return
            
            tasks_list = "\n".join([f"• <code>{tid}</code>" for tid in user_tasks.keys()])
            await update.message.reply_text(
                f"📋 <b>Your Active Tasks:</b>\n{tasks_list}\n\n"
                f"<b>To stop a task:</b> <code>/stop &lt;task_id&gt;</code>\n"
                f"<b>Example:</b> <code>/stop {list(user_tasks.keys())[0]}</code>",
                parse_mode='HTML'
            )
            return
        
        task_id = context.args[0]
        
        # Check if task exists and belongs to user
        if task_id not in self.active_tasks:
            await update.message.reply_text(f"❌ Task '<code>{task_id}</code>' not found.", parse_mode='HTML')
            return
        
        if self.active_tasks[task_id]['user_id'] != user_id:
            await update.message.reply_text("❌ You can only stop your own tasks.")
            return
        
        # Set stop flag
        self.stop_flags[task_id] = True
        
        await update.message.reply_text(
            f"🛑 <b>Stop Request Sent</b>\n\n"
            f"<b>Task:</b> <code>{task_id}</code>\n"
            f"Stopping... Please wait a moment.",
            parse_mode='HTML'
        )
    
    async def list_tasks(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """List all active forwarding tasks"""
        if not self.active_tasks:
            await update.message.reply_text("📭 <b>No active forwarding tasks.</b>", parse_mode='HTML')
            return
        
        tasks_info = []
        for task_id, task_data in self.active_tasks.items():
            if task_data['running']:
                elapsed = time.time() - task_data['start_time']
                minutes = int(elapsed // 60)
                seconds = int(elapsed % 60)
                
                tasks_info.append(
                    f"• <b>{task_id}</b>\n"
                    f"  👤 User: {task_data['user_id']}\n"
                    f"  ✅ Done: {task_data['successful']:,}\n"
                    f"  ❌ Failed: {task_data['failed']:,}\n"
                    f"  🔤 Replacements: {task_data.get('replacements', 0)}\n"
                    f"  ⏱️ Time: {minutes}m {seconds}s\n"
                    f"  🛑 Stop: <code>/stop {task_id}</code>"
                )
        
        await update.message.reply_text(
            f"📋 <b>Active Forwarding Tasks</b> ({len(tasks_info)})\n\n" +
            "\n\n".join(tasks_info),
            parse_mode='HTML'
        )

# Command handlers
async def forward_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Handle /forward command"""
    bot_instance = context.bot_data['bot_instance']
    await bot_instance.message_forwarder.forward_messages_range(update, context)

async def stop_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Handle /stop command"""
    bot_instance = context.bot_data['bot_instance']
    await bot_instance.message_forwarder.stop_forwarding(update, context)

async def tasks_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Handle /tasks command to list active tasks"""
    bot_instance = context.bot_data['bot_instance']
    await bot_instance.message_forwarder.list_tasks(update, context)
