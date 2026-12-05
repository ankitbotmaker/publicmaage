# mongodb_database.py - Multi-user MongoDB operations (isolated per owner_id)
import logging
from datetime import datetime
from pymongo import MongoClient
from config import MONGODB_URL

logger = logging.getLogger(__name__)


class MongoDBDatabase:
    def __init__(self):
        self.init_database()

    def init_database(self):
        """Initialize MongoDB connection and per-user indexes."""
        try:
            self.client = MongoClient(MONGODB_URL)
            self.db = self.client['channel_bot_db']

            self.channels = self.db['channels']
            self.broadcasts = self.db['broadcasts']

            # Migrate legacy single-owner unique index on channel_id if present
            try:
                existing_indexes = self.channels.index_information()
                if 'channel_id_1' in existing_indexes and existing_indexes['channel_id_1'].get('unique'):
                    self.channels.drop_index('channel_id_1')
                    logger.info("Dropped legacy unique channel_id_1 index for multi-user support")
            except Exception as idx_err:
                logger.warning(f"Could not inspect/drop legacy channel_id_1 index: {idx_err}")

            # Each (owner_id, channel_id) pair is unique so users stay isolated
            self.channels.create_index([('owner_id', 1), ('channel_id', 1)], unique=True)
            self.channels.create_index('channel_id')
            self.broadcasts.create_index([('owner_id', 1), ('broadcast_id', 1)], unique=True)
            self.broadcasts.create_index('delete_at')

            logger.info("✅ MongoDB initialized successfully (multi-user mode)")
        except Exception as e:
            logger.error(f"❌ MongoDB connection error: {e}")
            raise

    # ─────────────────── CHANNEL FUNCTIONS (PER-USER) ───────────────────

    def register_channel(self, owner_id: int, channel_id, channel_name=None, channel_username=None):
        """Register or update a channel scoped to a specific owner_id."""
        try:
            owner_id = int(owner_id)
            channel_id_str = str(channel_id)
            existing_channel = self.channels.find_one({
                'owner_id': owner_id,
                'channel_id': channel_id_str,
            })

            if existing_channel:
                self.channels.update_one(
                    {'owner_id': owner_id, 'channel_id': channel_id_str},
                    {
                        '$set': {
                            'channel_name': channel_name or existing_channel.get('channel_name', ''),
                            'channel_username': (
                                channel_username
                                if channel_username is not None
                                else existing_channel.get('channel_username', '')
                            ),
                            'last_activity': datetime.now(),
                            'is_active': True,
                        }
                    },
                )
                logger.info(f"📊 Channel updated for user {owner_id}: {channel_id_str}")
                return False, "Channel already registered in your list. Activity updated!"

            channel_data = {
                'owner_id': owner_id,
                'channel_id': channel_id_str,
                'channel_name': channel_name,
                'channel_username': channel_username,
                'registered_date': datetime.now(),
                'is_active': True,
                'forward_count': 0,
                'last_activity': datetime.now(),
                'current_members': 0,
            }
            self.channels.insert_one(channel_data)
            logger.info(f"✅ New channel registered for user {owner_id}: {channel_id_str} - {channel_name}")
            return True, "✅ Channel registered successfully!"

        except Exception as e:
            logger.error(f"❌ Registration error: {e}")
            return False, f"❌ Registration failed: {str(e)}"

    def get_registered_channels(self, owner_id: int):
        """Get all active registered channels belonging to owner_id."""
        try:
            owner_id = int(owner_id)
            channels = list(
                self.channels.find({'owner_id': owner_id, 'is_active': True}).sort('registered_date', -1)
            )
            result = []
            for channel in channels:
                result.append((
                    channel['channel_id'],
                    channel.get('channel_name', ''),
                    channel.get('channel_username', ''),
                    channel.get('registered_date', datetime.now()),
                    channel.get('forward_count', 0),
                    channel.get('last_activity', datetime.now()),
                    channel.get('current_members', 0),
                ))
            return result
        except Exception as e:
            logger.error(f"❌ Get channels error: {e}")
            return []

    def get_all_channels(self, owner_id: int):
        """Get all registered channels with full details for owner_id."""
        try:
            owner_id = int(owner_id)
            channels = list(
                self.channels.find({'owner_id': owner_id}).sort('registered_date', -1)
            )
            result = []
            for channel in channels:
                result.append({
                    'owner_id': owner_id,
                    'channel_id': channel['channel_id'],
                    'channel_name': channel.get('channel_name', 'Unknown Channel'),
                    'channel_username': channel.get('channel_username', ''),
                    'registered_date': channel.get('registered_date', datetime.now()),
                    'forward_count': channel.get('forward_count', 0),
                    'last_activity': channel.get('last_activity', datetime.now()),
                    'current_members': channel.get('current_members', 0),
                    'is_active': channel.get('is_active', True),
                })
            return result
        except Exception as e:
            logger.error(f"❌ Get all channels error: {e}")
            return []

    def get_all_active_channels_global(self):
        """Get all unique active channels across all users (for master owner)."""
        try:
            channels = list(
                self.channels.find({'is_active': True}).sort('registered_date', -1)
            )
            seen = set()
            result = []
            for channel in channels:
                cid = channel['channel_id']
                if cid in seen:
                    continue
                seen.add(cid)
                result.append((
                    cid,
                    channel.get('channel_name', ''),
                    channel.get('channel_username', ''),
                    channel.get('registered_date', datetime.now()),
                    channel.get('forward_count', 0),
                    channel.get('last_activity', datetime.now()),
                    channel.get('current_members', 0),
                    channel.get('owner_id'),
                ))
            return result
        except Exception as e:
            logger.error(f"❌ Get global active channels error: {e}")
            return []

    def get_all_channels_global(self):
        """Get all channel records across all users (for master owner health check)."""
        try:
            channels = list(self.channels.find({}).sort('registered_date', -1))
            result = []
            for channel in channels:
                result.append({
                    'owner_id': channel.get('owner_id'),
                    'channel_id': channel['channel_id'],
                    'channel_name': channel.get('channel_name', 'Unknown Channel'),
                    'channel_username': channel.get('channel_username', ''),
                    'registered_date': channel.get('registered_date', datetime.now()),
                    'forward_count': channel.get('forward_count', 0),
                    'last_activity': channel.get('last_activity', datetime.now()),
                    'current_members': channel.get('current_members', 0),
                    'is_active': channel.get('is_active', True),
                })
            return result
        except Exception as e:
            logger.error(f"❌ Get global all channels error: {e}")
            return []

    def remove_channel(self, owner_id: int, channel_id):
        """Remove a channel belonging to owner_id from database."""
        try:
            result = self.channels.delete_one({
                'owner_id': int(owner_id),
                'channel_id': str(channel_id),
            })
            if result.deleted_count > 0:
                logger.info(f"✅ Channel removed for user {owner_id}: {channel_id}")
                return True
            return False
        except Exception as e:
            logger.error(f"❌ Remove channel error: {e}")
            return False

    def remove_channel_everywhere(self, channel_id):
        """Remove all records of a channel when the bot itself is kicked/left."""
        try:
            result = self.channels.delete_many({'channel_id': str(channel_id)})
            if result.deleted_count > 0:
                logger.info(f"🗑️ Removed {result.deleted_count} record(s) for kicked/left channel: {channel_id}")
            return result.deleted_count
        except Exception as e:
            logger.error(f"❌ Remove channel everywhere error: {e}")
            return 0

    def update_channel_member_count(self, owner_id: int, channel_id, member_count: int):
        """Update current member count for owner_id's channel."""
        try:
            self.channels.update_one(
                {'owner_id': int(owner_id), 'channel_id': str(channel_id)},
                {
                    '$set': {
                        'current_members': member_count,
                        'last_activity': datetime.now(),
                    }
                },
            )
        except Exception as e:
            logger.error(f"Member count update error: {e}")

    # ─────────────────── BROADCAST & DELETE FUNCTIONS (PER-USER) ───────────────────

    def save_broadcast(
        self,
        owner_id: int,
        broadcast_id: str,
        broadcast_results: dict,
        original_message_id=None,
        completion_message_id=None,
        chat_id=None,
        delete_at=None,
    ):
        """Save broadcast data scoped to owner_id so users cannot touch each other's broadcasts."""
        try:
            owner_id = int(owner_id)
            sanitized_results = (
                {str(k): v for k, v in broadcast_results.items()}
                if isinstance(broadcast_results, dict)
                else broadcast_results
            )
            doc = {
                'owner_id': owner_id,
                'broadcast_id': broadcast_id,
                'results': sanitized_results,
                'original_message_id': original_message_id,
                'completion_message_id': completion_message_id,
                'chat_id': chat_id,
                'created_at': datetime.now(),
            }
            if delete_at:
                doc['delete_at'] = delete_at
            self.broadcasts.update_one(
                {'owner_id': owner_id, 'broadcast_id': broadcast_id},
                {'$set': doc},
                upsert=True,
            )
            logger.info(f"✅ Broadcast saved for user {owner_id}: {broadcast_id}")
        except Exception as e:
            logger.error(f"❌ Save broadcast error: {e}")

    def get_broadcast(self, broadcast_id: str, owner_id: int | None = None):
        """Get broadcast results. If owner_id is given, enforces ownership."""
        try:
            query = {'broadcast_id': broadcast_id}
            if owner_id is not None:
                query['owner_id'] = int(owner_id)
            doc = self.broadcasts.find_one(query)
            if doc:
                return doc.get('results', {})
            return None
        except Exception as e:
            logger.error(f"❌ Get broadcast error: {e}")
            return None

    def get_broadcast_id_by_message(self, message_id: int, owner_id: int, chat_id: int | None = None):
        """Find broadcast_id owned by owner_id matching original or completion message ID."""
        try:
            query = {
                'owner_id': int(owner_id),
                '$or': [
                    {'original_message_id': message_id},
                    {'completion_message_id': message_id},
                ],
            }
            if chat_id is not None:
                query['$and'] = [
                    {
                        '$or': [
                            {'chat_id': chat_id},
                            {'chat_id': {'$exists': False}},
                            {'chat_id': None},
                        ]
                    }
                ]
            doc = self.broadcasts.find_one(query, sort=[('created_at', -1)])
            if doc:
                return doc.get('broadcast_id')
            return None
        except Exception as e:
            logger.error(f"❌ Get broadcast by message error: {e}")
            return None

    def delete_broadcast(self, broadcast_id: str, owner_id: int | None = None):
        """Delete broadcast record from MongoDB after deletion."""
        try:
            query = {'broadcast_id': broadcast_id}
            if owner_id is not None:
                query['owner_id'] = int(owner_id)
            self.broadcasts.delete_one(query)
            logger.info(f"🗑️ Broadcast deleted from DB: {broadcast_id}")
        except Exception as e:
            logger.error(f"❌ Delete broadcast error: {e}")

    def clear_broadcast_delete_at(self, broadcast_id: str, owner_id: int | None = None):
        """Unset delete_at so unrecoverable auto-delete tasks do not retry infinitely."""
        try:
            query = {'broadcast_id': broadcast_id}
            if owner_id is not None:
                query['owner_id'] = int(owner_id)
            self.broadcasts.update_one(query, {'$unset': {'delete_at': ''}})
        except Exception as e:
            logger.error(f"❌ Clear broadcast delete_at error: {e}")

    def get_due_auto_delete_broadcasts(self):
        """Get all broadcasts whose delete_at <= datetime.now()."""
        try:
            now = datetime.now()
            return list(self.broadcasts.find({
                'delete_at': {'$lte': now, '$ne': None}
            }))
        except Exception as e:
            logger.error(f"❌ Get due auto delete broadcasts error: {e}")
            return []

    def close(self):
        """Close MongoDB connection."""
        if self.client:
            self.client.close()
            logger.info("MongoDB connection closed.")
