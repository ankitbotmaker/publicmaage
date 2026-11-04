# mongodb_database.py - MongoDB operations
import logging
from pymongo import MongoClient
from datetime import datetime
import os
from config import MONGODB_URL

logger = logging.getLogger(__name__)

class MongoDBDatabase:
    def __init__(self):
        self.init_database()
    
    def init_database(self):
        """Initialize MongoDB connection"""
        try:
            # MongoDB connection URL from environment variable
            self.client = MongoClient(MONGODB_URL)
            self.db = self.client['channel_bot_db']
            
            # Create collections
            self.channels = self.db['channels']
            self.member_counts = self.db['member_counts']
            self.broadcasts = self.db['broadcasts']
            self.banned_users = self.db['banned_users']
            self.bot_admins = self.db['bot_admins']
            self.settings = self.db['settings']
            self.scheduled_broadcasts = self.db['scheduled_broadcasts']
            
            # Create indexes
            self.channels.create_index('channel_id', unique=True)
            self.member_counts.create_index([('channel_id', 1), ('record_date', -1)])
            self.banned_users.create_index('user_id', unique=True)
            self.bot_admins.create_index('user_id', unique=True)
            self.settings.create_index('setting_name', unique=True)
            self.scheduled_broadcasts.create_index('schedule_id', unique=True)
            self.scheduled_broadcasts.create_index([('status', 1), ('schedule_time', 1)])
            self.broadcasts.create_index('delete_at')
            
            logger.info("✅ MongoDB initialized successfully")
        except Exception as e:
            logger.error(f"❌ MongoDB connection error: {e}")
            raise
    
    def register_channel(self, channel_id, channel_name=None, channel_username=None):
        """Register channel in database"""
        try:
            # Check if channel already exists
            existing_channel = self.channels.find_one({'channel_id': str(channel_id)})
            
            if existing_channel:
                # Update activity for existing channel
                self.channels.update_one(
                    {'channel_id': str(channel_id)},
                    {
                        '$set': {
                            'last_activity': datetime.now(),
                            'is_active': True
                        }
                    }
                )
                logger.info(f"📊 Channel activity updated: {channel_id}")
                return False, "Channel already registered. Activity updated!"
            else:
                # Register new channel
                channel_data = {
                    'channel_id': str(channel_id),
                    'channel_name': channel_name,
                    'channel_username': channel_username,
                    'registered_date': datetime.now(),
                    'is_active': True,
                    'forward_count': 0,
                    'last_activity': datetime.now(),
                    'current_members': 0
                }
                self.channels.insert_one(channel_data)
                logger.info(f"✅ New channel registered: {channel_id} - {channel_name}")
                return True, "✅ Channel registered successfully!"
                
        except Exception as e:
            logger.error(f"❌ Registration error: {e}")
            return False, f"❌ Registration failed: {str(e)}"
    
    def increment_forward_count(self, channel_id):
        """Increment forward message count"""
        try:
            self.channels.update_one(
                {'channel_id': str(channel_id)},
                {
                    '$inc': {'forward_count': 1},
                    '$set': {'last_activity': datetime.now()}
                }
            )
        except Exception as e:
            logger.error(f"❌ Forward count error: {e}")
    
    def get_registered_channels(self):
        """Get all registered channels"""
        try:
            channels = list(self.channels.find(
                {'is_active': True}
            ).sort('registered_date', -1))
            
            # Convert MongoDB documents to tuple format for compatibility
            result = []
            for channel in channels:
                result.append((
                    channel['channel_id'],
                    channel.get('channel_name', ''),
                    channel.get('channel_username', ''),
                    channel.get('registered_date', datetime.now()),
                    channel.get('forward_count', 0),
                    channel.get('last_activity', datetime.now()),
                    channel.get('current_members', 0)  # Added current members
                ))
            return result
        except Exception as e:
            logger.error(f"❌ Get channels error: {e}")
            return []
    
    def get_all_channels(self):
        """Get all registered channels with full details"""
        try:
            channels = list(self.channels.find({}).sort('registered_date', -1))
            
            # Convert to list of dictionaries with all fields
            result = []
            for channel in channels:
                result.append({
                    'channel_id': channel['channel_id'],
                    'channel_name': channel.get('channel_name', 'Unknown Channel'),
                    'channel_username': channel.get('channel_username', ''),
                    'registered_date': channel.get('registered_date', datetime.now()),
                    'forward_count': channel.get('forward_count', 0),
                    'last_activity': channel.get('last_activity', datetime.now()),
                    'current_members': channel.get('current_members', 0),
                    'is_active': channel.get('is_active', True)
                })
            return result
        except Exception as e:
            logger.error(f"❌ Get all channels error: {e}")
            return []
    
    def remove_channel(self, channel_id):
        """Remove a channel from database"""
        try:
            result = self.channels.delete_one({'channel_id': str(channel_id)})
            
            if result.deleted_count > 0:
                logger.info(f"✅ Channel removed from database: {channel_id}")
                return True
            else:
                logger.warning(f"⚠️ Channel not found for removal: {channel_id}")
                return False
                
        except Exception as e:
            logger.error(f"❌ Remove channel error: {e}")
            return False

    def add_bot_admin(self, user_id: int):
        """Add a user as a bot admin"""
        try:
            self.bot_admins.update_one(
                {'user_id': user_id},
                {'$set': {'user_id': user_id, 'added_at': datetime.now()}},
                upsert=True
            )
            return True
        except Exception as e:
            logger.error(f"❌ Add bot admin error: {e}")
            return False

    def remove_bot_admin(self, user_id: int):
        """Remove a user from bot admins"""
        try:
            result = self.bot_admins.delete_one({'user_id': user_id})
            return result.deleted_count > 0
        except Exception as e:
            logger.error(f"❌ Remove bot admin error: {e}")
            return False

    def get_bot_admins(self):
        """Get list of all dynamic bot admin user IDs"""
        try:
            return [doc['user_id'] for doc in self.bot_admins.find()]
        except Exception as e:
            logger.error(f"❌ Get bot admins error: {e}")
            return []
    
    def deactivate_channel(self, channel_id):
        """Deactivate a channel instead of removing it (alternative approach)"""
        try:
            result = self.channels.update_one(
                {'channel_id': str(channel_id)},
                {
                    '$set': {
                        'is_active': False,
                        'deactivated_date': datetime.now()
                    }
                }
            )
            
            if result.modified_count > 0:
                logger.info(f"✅ Channel deactivated: {channel_id}")
                return True
            else:
                logger.warning(f"⚠️ Channel not found for deactivation: {channel_id}")
                return False
                
        except Exception as e:
            logger.error(f"❌ Deactivate channel error: {e}")
            return False
    
    def update_channel_member_count(self, channel_id, member_count):
        """Update channel member count and record in history"""
        try:
            # Update current member count in channels collection
            self.channels.update_one(
                {'channel_id': str(channel_id)},
                {
                    '$set': {
                        'current_members': member_count,
                        'last_activity': datetime.now()
                    }
                }
            )
            
            # Record in member_counts collection for history
            member_count_record = {
                'channel_id': str(channel_id),
                'member_count': member_count,
                'record_date': datetime.now()
            }
            self.member_counts.insert_one(member_count_record)
            
            logger.info(f"Member count updated for channel: {channel_id} - {member_count}")
        except Exception as e:
            logger.error(f"Member count update error: {e}")
    
    def get_today_growth(self, channel_id):
        """Calculate today's member growth"""
        try:
            today_start = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
            yesterday_start = today_start.replace(day=today_start.day-1)
            
            # Get today's latest count
            today_record = self.member_counts.find_one(
                {
                    'channel_id': str(channel_id),
                    'record_date': {'$gte': today_start}
                },
                sort=[('record_date', -1)]
            )
            
            # Get yesterday's latest count
            yesterday_record = self.member_counts.find_one(
                {
                    'channel_id': str(channel_id),
                    'record_date': {'$gte': yesterday_start, '$lt': today_start}
                },
                sort=[('record_date', -1)]
            )
            
            if today_record and yesterday_record:
                growth = today_record['member_count'] - yesterday_record['member_count']
                return f"+{growth}" if growth > 0 else str(growth)
            elif today_record:
                return "New tracking"
            else:
                return "No data"
                
        except Exception as e:
            logger.error(f"Growth calculation error: {e}")
            return "Error"
    
    def get_channel_stats(self):
        """Get overall channel statistics"""
        try:
            total_channels = self.channels.count_documents({'is_active': True})
            total_members = self.channels.aggregate([
                {'$match': {'is_active': True}},
                {'$group': {'_id': None, 'total_members': {'$sum': '$current_members'}}}
            ])
            
            total_members_result = list(total_members)
            total_members_count = total_members_result[0]['total_members'] if total_members_result else 0
            
            return {
                'total_channels': total_channels,
                'total_members': total_members_count
            }
        except Exception as e:
            logger.error(f"Channel stats error: {e}")
            return {'total_channels': 0, 'total_members': 0}
    
    def cleanup_inactive_channels(self, days_inactive=30):
        """Clean up channels that have been inactive for specified days"""
        try:
            cutoff_date = datetime.now().replace(day=datetime.now().day - days_inactive)
            
            result = self.channels.update_many(
                {
                    'last_activity': {'$lt': cutoff_date},
                    'is_active': True
                },
                {
                    '$set': {
                        'is_active': False,
                        'cleanup_date': datetime.now()
                    }
                }
            )
            
            logger.info(f"🧹 Cleaned up {result.modified_count} inactive channels")
            return result.modified_count
            
        except Exception as e:
            logger.error(f"Cleanup error: {e}")
            return 0
    
    # ─────────────────── BROADCAST FUNCTIONS ───────────────────

    def save_broadcast(self, broadcast_id, broadcast_results, original_message_id=None, completion_message_id=None, delete_at=None):
        """Save broadcast data to MongoDB so it survives bot restarts"""
        try:
            # Ensure all keys in broadcast_results are strings for BSON compliance
            sanitized_results = {str(k): v for k, v in broadcast_results.items()} if isinstance(broadcast_results, dict) else broadcast_results
            doc = {
                'broadcast_id': broadcast_id,
                'results': sanitized_results,
                'original_message_id': original_message_id,
                'completion_message_id': completion_message_id,
                'created_at': datetime.now()
            }
            if delete_at:
                doc['delete_at'] = delete_at
            self.broadcasts.update_one(
                {'broadcast_id': broadcast_id},
                {'$set': doc},
                upsert=True
            )
            logger.info(f"✅ Broadcast saved to DB: {broadcast_id}")
        except Exception as e:
            logger.error(f"❌ Save broadcast error: {e}")

    def get_broadcast(self, broadcast_id):
        """Get broadcast data from MongoDB"""
        try:
            doc = self.broadcasts.find_one({'broadcast_id': broadcast_id})
            if doc:
                return doc.get('results', {})
            return None
        except Exception as e:
            logger.error(f"❌ Get broadcast error: {e}")
            return None

    def get_broadcast_id_by_message(self, message_id):
        """Find broadcast_id using original message ID or completion message ID"""
        try:
            doc = self.broadcasts.find_one({
                '$or': [
                    {'original_message_id': message_id},
                    {'completion_message_id': message_id}
                ]
            })
            if doc:
                return doc.get('broadcast_id')
            return None
        except Exception as e:
            logger.error(f"❌ Get broadcast by message error: {e}")
            return None

    def delete_broadcast(self, broadcast_id):
        """Delete broadcast record from MongoDB after deletion"""
        try:
            self.broadcasts.delete_one({'broadcast_id': broadcast_id})
            logger.info(f"🗑️ Broadcast deleted from DB: {broadcast_id}")
        except Exception as e:
            logger.error(f"❌ Delete broadcast error: {e}")

    def set_broadcast_delete_at(self, broadcast_id, delete_at):
        """Set or update auto-delete time for a broadcast"""
        try:
            self.broadcasts.update_one(
                {'broadcast_id': broadcast_id},
                {'$set': {'delete_at': delete_at}}
            )
            return True
        except Exception as e:
            logger.error(f"❌ Set broadcast delete_at error: {e}")
            return False

    def remove_broadcast_delete_at(self, broadcast_id):
        """Remove auto-delete timer from a broadcast"""
        try:
            self.broadcasts.update_one(
                {'broadcast_id': broadcast_id},
                {'$unset': {'delete_at': ""}}
            )
            return True
        except Exception as e:
            logger.error(f"❌ Remove broadcast delete_at error: {e}")
            return False

    def get_due_auto_delete_broadcasts(self):
        """Get all broadcasts whose delete_at <= datetime.now()"""
        try:
            now = datetime.now()
            return list(self.broadcasts.find({
                'delete_at': {'$lte': now, '$ne': None}
            }))
        except Exception as e:
            logger.error(f"❌ Get due auto delete broadcasts error: {e}")
            return []

    # ─────────────────── SCHEDULED BROADCASTS ───────────────────

    def save_scheduled_broadcast(self, schedule_doc):
        """Save or update a scheduled broadcast"""
        try:
            self.scheduled_broadcasts.update_one(
                {'schedule_id': schedule_doc['schedule_id']},
                {'$set': schedule_doc},
                upsert=True
            )
            return True
        except Exception as e:
            logger.error(f"❌ Save scheduled broadcast error: {e}")
            return False

    def get_scheduled_broadcast(self, schedule_id):
        """Get a scheduled broadcast by ID"""
        try:
            return self.scheduled_broadcasts.find_one({'schedule_id': schedule_id})
        except Exception as e:
            logger.error(f"❌ Get scheduled broadcast error: {e}")
            return None

    def get_all_pending_scheduled_broadcasts(self):
        """Get all pending scheduled broadcasts ordered by schedule_time"""
        try:
            return list(self.scheduled_broadcasts.find({'status': 'pending'}).sort('schedule_time', 1))
        except Exception as e:
            logger.error(f"❌ Get all pending scheduled broadcasts error: {e}")
            return []

    def get_due_scheduled_broadcasts(self):
        """Get all scheduled broadcasts that are due to be sent"""
        try:
            now = datetime.now()
            return list(self.scheduled_broadcasts.find({
                'status': 'pending',
                'schedule_time': {'$lte': now}
            }))
        except Exception as e:
            logger.error(f"❌ Get due scheduled broadcasts error: {e}")
            return []

    def update_scheduled_broadcast_status(self, schedule_id, status, broadcast_id=None, error_msg=None):
        """Update status of a scheduled broadcast"""
        try:
            update_data = {
                'status': status,
                'updated_at': datetime.now()
            }
            if broadcast_id:
                update_data['broadcast_id'] = broadcast_id
            if error_msg:
                update_data['error'] = error_msg
            self.scheduled_broadcasts.update_one(
                {'schedule_id': schedule_id},
                {'$set': update_data}
            )
            return True
        except Exception as e:
            logger.error(f"❌ Update scheduled broadcast status error: {e}")
            return False

    def cancel_scheduled_broadcast(self, schedule_id):
        """Cancel and delete a pending scheduled broadcast"""
        try:
            result = self.scheduled_broadcasts.delete_one({
                'schedule_id': schedule_id,
                'status': 'pending'
            })
            return result.deleted_count > 0
        except Exception as e:
            logger.error(f"❌ Cancel scheduled broadcast error: {e}")
            return False

    # ────────────────────────────────────────────────────────────

    def close(self):
        """Close MongoDB connection"""
        if self.client:
            self.client.close()
            logger.info("MongoDB connection closed.")

    # ─────────────────── BAN FUNCTIONS ───────────────────

    def add_banned_user(self, user_id: int):
        """Add a user to the global banned list"""
        try:
            self.banned_users.update_one(
                {'user_id': user_id},
                {'$set': {'user_id': user_id, 'banned_at': datetime.now()}},
                upsert=True
            )
            logger.info(f"User {user_id} added to global banned list.")
        except Exception as e:
            logger.error(f"Error adding banned user: {e}")

    def remove_banned_user(self, user_id: int):
        """Remove a user from the global banned list"""
        try:
            self.banned_users.delete_one({'user_id': user_id})
            logger.info(f"User {user_id} removed from global banned list.")
        except Exception as e:
            logger.error(f"Error removing banned user: {e}")

    def get_all_banned_users(self) -> list:
        """Get all globally banned user IDs"""
        try:
            docs = self.banned_users.find({}, {'user_id': 1, '_id': 0})
            return [doc['user_id'] for doc in docs]
        except Exception as e:
            logger.error(f"Error fetching banned users: {e}")
            return []

    def is_user_banned(self, user_id: int) -> bool:
        """Check if a specific user ID is in the global banned list"""
        try:
            return self.banned_users.find_one({'user_id': int(user_id)}) is not None
        except Exception as e:
            logger.error(f"Error checking if user {user_id} is banned: {e}")
            return False

    # ---------- Bot token & user tracking helpers ----------
    def add_bot_token(self, token: str, added_by: int) -> None:
        """Store a child‑bot token.
        If the token already exists it updates the admin who added it.
        """
        try:
            self.db.bots.update_one(
                {"token": token},
                {"$set": {"added_by": added_by, "added_at": datetime.utcnow()}},
                upsert=True,
            )
            logger.info(f"✅ Bot token stored/updated: {token[:4]}••••{token[-4:]}")
        except Exception as e:
            logger.error(f"❌ add_bot_token error: {e}")
            raise

    def get_all_bot_tokens(self) -> list[str]:
        """Return a list of every stored child‑bot token."""
        try:
            return [doc["token"] for doc in self.db.bots.find({}, {"token": 1, "_id": 0})]
        except Exception as e:
            logger.error(f"❌ get_all_bot_tokens error: {e}")
            return []

    def add_user_for_bot(self, bot_token: str, user_id: int) -> None:
        """Register a Telegram user ID that has interacted with a specific bot.
        Duplicate entries are ignored thanks to an upsert with $setOnInsert.
        """
        try:
            self.db.bot_users.update_one(
                {"bot_token": bot_token, "user_id": user_id},
                {"$setOnInsert": {"added_at": datetime.utcnow()}},
                upsert=True,
            )
            logger.info(f"✅ User {user_id} added for bot {bot_token[:4]}••••{bot_token[-4:]}")
        except Exception as e:
            logger.error(f"❌ add_user_for_bot error: {e}")
            raise

    def get_user_ids_for_bot(self, bot_token: str) -> list[int]:
        """Fetch all user IDs that ever used the given bot token."""
        try:
            cursor = self.db.bot_users.find({"bot_token": bot_token}, {"user_id": 1, "_id": 0})
            return [doc["user_id"] for doc in cursor]
        except Exception as e:
            logger.error(f"❌ get_user_ids_for_bot error: {e}")
            return []

    # ---------- Channel Reaction settings ----------
    def get_allowed_reactions(self) -> list:
        """Get globally configured allowed reactions for channels"""
        try:
            doc = self.settings.find_one({'setting_name': 'allowed_reactions'})
            if doc and 'reactions' in doc and doc['reactions']:
                return doc['reactions']
            # Default 5 reactions if not set
            return ["👍", "❤️", "🔥", "🎉", "🥰"]
        except Exception as e:
            logger.error(f"❌ Error fetching allowed reactions: {e}")
            return ["👍", "❤️", "🔥", "🎉", "🥰"]

    def set_allowed_reactions(self, reactions: list) -> bool:
        """Set globally configured allowed reactions for channels"""
        try:
            self.settings.update_one(
                {'setting_name': 'allowed_reactions'},
                {'$set': {'reactions': reactions, 'updated_at': datetime.utcnow()}},
                upsert=True
            )
            logger.info(f"✅ Allowed reactions updated in DB: {reactions}")
            return True
        except Exception as e:
            logger.error(f"❌ Error saving allowed reactions: {e}")
            return False

