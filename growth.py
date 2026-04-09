# growth.py - Automatic member count tracking and growth analysis
import logging
from datetime import datetime, timedelta
import asyncio
from telegram import Update
from telegram.ext import ContextTypes
from typing import List, Dict, Tuple
import html

logger = logging.getLogger(__name__)

class GrowthAnalyzer:
    def __init__(self, database):
        self.db = database
        self.last_analysis_date = None
    
    async def update_all_channel_member_counts(self, context: ContextTypes.DEFAULT_TYPE):
        """Update member counts for all registered channels"""
        try:
            logger.info("🔄 Starting automatic member count update for all channels...")
            
            channels = self.db.get_registered_channels()
            if not channels:
                logger.info("ℹ️ No channels found for member count update")
                return
            
            successful_updates = 0
            failed_updates = 0
            
            for channel in channels:
                channel_id, channel_name, _, _, _, _, _ = channel
                
                try:
                    # Get current member count from Telegram
                    chat_member_count = await context.bot.get_chat_member_count(channel_id)
                    
                    # Update in database
                    self.db.update_channel_member_count(channel_id, chat_member_count)
                    
                    successful_updates += 1
                    logger.info(f"✅ Updated member count for {channel_name}: {chat_member_count}")
                    
                    # Small delay to avoid rate limits
                    await asyncio.sleep(0.5)
                    
                except Exception as e:
                    failed_updates += 1
                    logger.error(f"❌ Failed to update member count for {channel_name}: {e}")
            
            logger.info(f"📊 Member count update completed: {successful_updates} successful, {failed_updates} failed")
            
        except Exception as e:
            logger.error(f"❌ Error in automatic member count update: {e}")
    
    def get_growth_analysis(self, channel_id: str, days: int = 7) -> Dict:
        """Get growth analysis for a specific channel"""
        try:
            end_date = datetime.now()
            start_date = end_date - timedelta(days=days)
            
            # Get member count records for the period
            records = list(self.db.member_counts.find({
                'channel_id': str(channel_id),
                'record_date': {'$gte': start_date, '$lte': end_date}
            }).sort('record_date', 1))
            
            if len(records) < 2:
                return {
                    'total_growth': 0,
                    'daily_average': 0,
                    'growth_percentage': 0,
                    'trend': 'stable',
                    'records_count': len(records)
                }
            
            # Calculate growth metrics
            initial_count = records[0]['member_count']
            final_count = records[-1]['member_count']
            total_growth = final_count - initial_count
            
            # Calculate daily growth
            days_diff = (end_date - start_date).days or 1
            daily_average = total_growth / days_diff
            
            # Calculate percentage growth
            growth_percentage = (total_growth / initial_count * 100) if initial_count > 0 else 0
            
            # Determine trend
            if daily_average > 5:
                trend = 'rapid_growth'
            elif daily_average > 1:
                trend = 'growth'
            elif daily_average < -1:
                trend = 'decline'
            else:
                trend = 'stable'
            
            return {
                'total_growth': total_growth,
                'daily_average': round(daily_average, 2),
                'growth_percentage': round(growth_percentage, 2),
                'trend': trend,
                'initial_count': initial_count,
                'final_count': final_count,
                'records_count': len(records),
                'period_days': days
            }
            
        except Exception as e:
            logger.error(f"Growth analysis error for channel {channel_id}: {e}")
            return {
                'total_growth': 0,
                'daily_average': 0,
                'growth_percentage': 0,
                'trend': 'error',
                'records_count': 0
            }
    
    def get_top_performing_channels(self, days: int = 7, limit: int = 10) -> List[Dict]:
        """Get top performing channels based on growth"""
        try:
            channels = self.db.get_registered_channels()
            if not channels:
                return []
            
            channel_performance = []
            
            for channel in channels:
                channel_id, channel_name, channel_username, _, _, _, current_members = channel
                
                analysis = self.get_growth_analysis(channel_id, days)
                
                if analysis['records_count'] >= 2:  # Only include channels with sufficient data
                    channel_data = {
                        'channel_id': channel_id,
                        'channel_name': channel_name,
                        'channel_username': channel_username,
                        'current_members': current_members,
                        'total_growth': analysis['total_growth'],
                        'daily_average': analysis['daily_average'],
                        'growth_percentage': analysis['growth_percentage'],
                        'trend': analysis['trend']
                    }
                    channel_performance.append(channel_data)
            
            # Sort by total growth (descending)
            channel_performance.sort(key=lambda x: x['total_growth'], reverse=True)
            
            return channel_performance[:limit]
            
        except Exception as e:
            logger.error(f"Error getting top performing channels: {e}")
            return []
    
    def get_growth_report(self, days: int = 7) -> Dict:
        """Generate comprehensive growth report for all channels"""
        try:
            channels = self.db.get_registered_channels()
            if not channels:
                return {
                    'total_channels': 0,
                    'total_members': 0,
                    'total_growth': 0,
                    'average_growth': 0,
                    'top_performers': [],
                    'trending_channels': []
                }
            
            total_members = 0
            total_growth = 0
            active_channels = 0
            
            for channel in channels:
                channel_id, _, _, _, _, _, current_members = channel
                total_members += current_members
                
                analysis = self.get_growth_analysis(channel_id, days)
                if analysis['records_count'] >= 2:
                    total_growth += analysis['total_growth']
                    active_channels += 1
            
            average_growth = total_growth / active_channels if active_channels > 0 else 0
            
            # Get top performers
            top_performers = self.get_top_performing_channels(days, 5)
            
            # Get trending channels (rapid growth)
            trending_channels = [ch for ch in self.get_top_performing_channels(days, 10) 
                               if ch['trend'] == 'rapid_growth']
            
            return {
                'total_channels': len(channels),
                'active_channels': active_channels,
                'total_members': total_members,
                'total_growth': total_growth,
                'average_growth': round(average_growth, 2),
                'top_performers': top_performers,
                'trending_channels': trending_channels[:3],
                'report_date': datetime.now(),
                'period_days': days
            }
            
        except Exception as e:
            logger.error(f"Error generating growth report: {e}")
            return {
                'total_channels': 0,
                'total_members': 0,
                'total_growth': 0,
                'average_growth': 0,
                'top_performers': [],
                'trending_channels': []
            }
    
    def get_channel_growth_history(self, channel_id: str, days: int = 30) -> List[Dict]:
        """Get daily growth history for a channel"""
        try:
            end_date = datetime.now()
            start_date = end_date - timedelta(days=days)
            
            # Get daily records
            pipeline = [
                {
                    '$match': {
                        'channel_id': str(channel_id),
                        'record_date': {'$gte': start_date, '$lte': end_date}
                    }
                },
                {
                    '$group': {
                        '_id': {
                            'year': {'$year': '$record_date'},
                            'month': {'$month': '$record_date'},
                            'day': {'$dayOfMonth': '$record_date'}
                        },
                        'member_count': {'$last': '$member_count'},
                        'date': {'$last': '$record_date'}
                    }
                },
                {
                    '$sort': {'date': 1}
                }
            ]
            
            daily_records = list(self.db.member_counts.aggregate(pipeline))
            
            # Calculate daily growth
            history = []
            for i in range(1, len(daily_records)):
                current = daily_records[i]
                previous = daily_records[i-1]
                
                daily_growth = current['member_count'] - previous['member_count']
                
                history.append({
                    'date': current['date'],
                    'member_count': current['member_count'],
                    'daily_growth': daily_growth,
                    'growth_percentage': round((daily_growth / previous['member_count'] * 100), 2) if previous['member_count'] > 0 else 0
                })
            
            return history
            
        except Exception as e:
            logger.error(f"Error getting growth history for channel {channel_id}: {e}")
            return []


async def scheduled_member_count_update(context: ContextTypes.DEFAULT_TYPE):
    """Scheduled job to update member counts every 6 hours"""
    try:
        bot_instance = context.bot_data.get('bot_instance')
        if bot_instance and hasattr(bot_instance, 'growth_analyzer'):
            await bot_instance.growth_analyzer.update_all_channel_member_counts(context)
    except Exception as e:
        logger.error(f"Error in scheduled member count update: {e}")


async def growth_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Handle /growth command for growth analysis"""
    try:
        bot_instance = context.bot_data['bot_instance']
        
        if not hasattr(bot_instance, 'growth_analyzer'):
            bot_instance.growth_analyzer = GrowthAnalyzer(bot_instance.db)
        
        # Check if specific channel is mentioned
        if context.args:
            channel_id = context.args[0]
            analysis = bot_instance.growth_analyzer.get_growth_analysis(channel_id)
            
            if analysis['records_count'] < 2:
                await update.message.reply_text("""
📊 Growth Analysis

❌ Insufficient data for analysis.

Please wait for at least 2 member count records to be collected.
Automatic updates happen every 6 hours.
""")
                return
            
            trend_emojis = {
                'rapid_growth': '🚀',
                'growth': '📈',
                'stable': '➡️',
                'decline': '📉',
                'error': '❌'
            }
            
            response = f"""
📊 Growth Analysis

📈 Performance (Last 7 Days):
• Total Growth: {analysis['total_growth']} members
• Daily Average: {analysis['daily_average']} members/day
• Growth Percentage: {analysis['growth_percentage']}%
• Trend: {trend_emojis[analysis['trend']]} {analysis['trend'].replace('_', ' ').title()}

📊 Member Count:
• Initial: {analysis['initial_count']} members
• Current: {analysis['final_count']} members
• Data Points: {analysis['records_count']} records
"""
            await update.message.reply_text(response)
            
        else:
            # Show overall growth report
            report = bot_instance.growth_analyzer.get_growth_report()
            
            response = f"""
📊 Overall Growth Report

📈 Summary (Last 7 Days):
• Total Channels: {report['total_channels']}
• Active Channels: {report['active_channels']}
• Total Members: {report['total_members']:,}
• Total Growth: {report['total_growth']} members
• Average Growth: {report['average_growth']} members/channel

🏆 Top Performers:
"""
            
            for i, channel in enumerate(report['top_performers'][:3], 1):
                channel_name = html.escape(channel['channel_name'])
                response += f"{i}. {channel_name}: +{channel['total_growth']} members\n"
            
            response += f"\n📅 Report Date: {report['report_date'].strftime('%Y-%m-%d %H:%M')}"
            
            await update.message.reply_text(response)
            
    except Exception as e:
        logger.error(f"Growth command error: {e}")
        await update.message.reply_text("❌ Error generating growth analysis.")


async def top_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Handle /top command for top performing channels"""
    try:
        bot_instance = context.bot_data['bot_instance']
        
        if not hasattr(bot_instance, 'growth_analyzer'):
            bot_instance.growth_analyzer = GrowthAnalyzer(bot_instance.db)
        
        days = 7
        if context.args and context.args[0].isdigit():
            days = min(int(context.args[0]), 30)  # Max 30 days
        
        top_channels = bot_instance.growth_analyzer.get_top_performing_channels(days, 10)
        
        if not top_channels:
            await update.message.reply_text("""
🏆 Top Performing Channels

❌ No sufficient data available yet.

Please wait for automatic member count updates (every 6 hours).
""")
            return
        
        response = f"""
🏆 Top Performing Channels (Last {days} Days)

"""
        
        for i, channel in enumerate(top_channels, 1):
            trend_emoji = '🚀' if channel['trend'] == 'rapid_growth' else '📈'
            channel_name = html.escape(channel['channel_name'])
            username = f"@{channel['channel_username']}" if channel['channel_username'] else "No username"
            
            response += f"{i}. {trend_emoji} {channel_name}\n"
            response += f"   👥 {channel['current_members']} members | "
            response += f"📈 +{channel['total_growth']} | "
            response += f"📊 {channel['growth_percentage']}%\n"
            response += f"   🔗 {username}\n\n"
        
        await update.message.reply_text(response)
        
    except Exception as e:
        logger.error(f"Top command error: {e}")
        await update.message.reply_text("❌ Error fetching top channels.")


async def stats_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Handle /stats command for detailed statistics"""
    try:
        bot_instance = context.bot_data['bot_instance']
        
        if not hasattr(bot_instance, 'growth_analyzer'):
            bot_instance.growth_analyzer = GrowthAnalyzer(bot_instance.db)
        
        # Get overall statistics
        channels = bot_instance.db.get_registered_channels()
        total_members = sum(channel[6] for channel in channels)  # current_members is at index 6
        total_forwards = sum(channel[4] for channel in channels)  # forward_count is at index 4
        
        # Get growth report
        report = bot_instance.growth_analyzer.get_growth_report()
        
        response = f"""
📊 Bot Statistics

📈 Channel Overview:
• Total Channels: {len(channels)}
• Total Members: {total_members:,}
• Total Forwards: {total_forwards}

🚀 Growth (Last 7 Days):
• Total Growth: {report['total_growth']} members
• Average Growth: {report['average_growth']} members/day
• Active Channels: {report['active_channels']}

🎯 System:
• Last Update: {datetime.now().strftime('%Y-%m-%d %H:%M')}
• Next Update: {(datetime.now() + timedelta(hours=6)).strftime('%Y-%m-%d %H:%M')}
• Member Count Updates: Every 6 hours
"""
        await update.message.reply_text(response)
        
    except Exception as e:
        logger.error(f"Stats command error: {e}")
        await update.message.reply_text("❌ Error fetching statistics.")
