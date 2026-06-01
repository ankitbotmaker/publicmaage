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
            self.broadcast_msg_map = self.db['broadcast_msg_map']
            
            # Create indexes
            self.channels.create_index('channel_id', unique=True)
            self.member_counts.create_index([('channel_id', 1), ('record_date', -1)])
            self.broadcasts.create_index('broadcast_id', unique=True)
            self.broadcast_msg_map.create_index('message_id', unique=True)
            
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
    
    # ==================== BROADCAST FUNCTIONS ====================
    
    def save_broadcast(self, broadcast_id, broadcast_results):
        """Save broadcast data to MongoDB (persistent storage)"""
        try:
            self.broadcasts.update_one(
                {'broadcast_id': broadcast_id},
                {
                    '$set': {
                        'broadcast_id': broadcast_id,
                        'results': broadcast_results,
                        'created_at': datetime.now()
                    }
                },
                upsert=True
            )
            logger.info(f"✅ Broadcast saved to MongoDB: {broadcast_id}")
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
    
    def delete_broadcast(self, broadcast_id):
        """Delete broadcast data from MongoDB after deletion"""
        try:
            self.broadcasts.delete_one({'broadcast_id': broadcast_id})
            logger.info(f"✅ Broadcast deleted from MongoDB: {broadcast_id}")
        except Exception as e:
            logger.error(f"❌ Delete broadcast error: {e}")
    
    def save_msg_to_broadcast_map(self, message_id, broadcast_id):
        """Map original message ID to broadcast ID"""
        try:
            self.broadcast_msg_map.update_one(
                {'message_id': message_id},
                {'$set': {'message_id': message_id, 'broadcast_id': broadcast_id}},
                upsert=True
            )
        except Exception as e:
            logger.error(f"❌ Save msg map error: {e}")
    
    def get_broadcast_id_by_msg(self, message_id):
        """Get broadcast ID using original message ID"""
        try:
            doc = self.broadcast_msg_map.find_one({'message_id': message_id})
            if doc:
                return doc.get('broadcast_id')
            return None
        except Exception as e:
            logger.error(f"❌ Get broadcast ID by msg error: {e}")
            return None
    
    def delete_msg_broadcast_map(self, broadcast_id):
        """Remove message-to-broadcast mapping after deletion"""
        try:
            self.broadcast_msg_map.delete_many({'broadcast_id': broadcast_id})
        except Exception as e:
            logger.error(f"❌ Delete msg map error: {e}")
    
    def close(self):
        """Close MongoDB connection"""
        if self.client:
            self.client.close()
            logger.info("MongoDB connection closed.")
