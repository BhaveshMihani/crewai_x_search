import os
import time
import json
from datetime import datetime, timedelta
from dotenv import load_dotenv
import tweepy
from rich import print

# Constants for rate-limit handling
MAX_RETRIES = 3
BACKOFF_SECONDS = 120  # 2 minutes
BATCH_SIZE = 100

# Load environment variables
load_dotenv()

# Initialize Twitter client without long waits
x_client = tweepy.Client(
    bearer_token=os.getenv("X_API_KEY"),
    wait_on_rate_limit=False
)

def generate_keywords_local():
    """Generate keywords for US financial markets."""
    return [
        "US stock market",
        "Wall Street",
        "Federal Reserve",
        "S&P 500",
        "Dow Jones",
        "NASDAQ",
        "US inflation",
        "Fed rate",
        "Stock analysis",
        "Market trends"
    ]

def fetch_users_in_batch(user_ids):
    """Batch fetch user profiles with capped retry on rate-limit."""
    retries = 0
    while retries <= MAX_RETRIES:
        try:
            resp = x_client.get_users(
                ids=user_ids,
                user_fields=['public_metrics', 'username']
            )
            return {u.id: u for u in resp.data or []}
        except tweepy.TooManyRequests:
            retries += 1
            print(f"[yellow]Rate limit on batch fetch, retry {retries}/{MAX_RETRIES} after {BACKOFF_SECONDS}s[/]")
            time.sleep(BACKOFF_SECONDS)
    print("[red]Exceeded max retries for batch fetch, skipping these users[/]")
    return {}

def search_users_logic(keywords):
    """Search for X users based on keywords with short back-off."""
    all_users = {}  # uid -> list of tweet_dates
    fourteen_days_ago = datetime.now() - timedelta(days=14)

    # Phase 1: Collect tweets per keyword
    for kw in keywords:
        print(f"[cyan]Searching for: {kw}[/]")
        tweets = None
        for attempt in range(MAX_RETRIES + 1):
            try:
                tweets = x_client.search_recent_tweets(
                    query=f'"{kw}" lang:en',
                    max_results=20,
                    tweet_fields=['author_id', 'created_at']
                )
                break
            except tweepy.TooManyRequests:
                print(f"[yellow]Search rate limit for '{kw}', sleeping {BACKOFF_SECONDS}s[/]")
                time.sleep(BACKOFF_SECONDS)
        if not tweets or not tweets.data:
            continue

        for t in tweets.data:
            uid = t.author_id
            all_users.setdefault(uid, []).append(t.created_at)
        time.sleep(1)  # throttle between keyword searches

    total_found = len(all_users)
    filtered = []

    # Phase 2: Batch lookup and filter users
    author_ids = list(all_users.keys())
    for i in range(0, len(author_ids), BATCH_SIZE):
        batch = author_ids[i:i + BATCH_SIZE]
        users_data = fetch_users_in_batch(batch)

        for uid in batch:
            user = users_data.get(uid)
            if not user:
                continue
            followers = user.public_metrics['followers_count']
            if followers < 5000:
                continue

            # Count tweets in last 14 days
            recent_count = 0
            for td in all_users[uid]:
                td_obj = datetime.fromisoformat(td.replace('Z', '+00:00')) if isinstance(td, str) else td
                if td_obj.replace(tzinfo=None) >= fourteen_days_ago:
                    recent_count += 1

            if recent_count >= 5:
                filtered.append({
                    'id': uid,
                    'username': user.username,
                    'followers': followers,
                    'recent_tweet_count': recent_count
                })
        time.sleep(1)  # throttle between batches

    return {'users': filtered, 'total_found': total_found}

def format_results_logic(data):
    """Format results into JSON structure."""
    start = time.time()
    formatted = []
    for u in data['users']:
        avg = (u['recent_tweet_count'] / 14) * 7
        formatted.append({
            'url': f"https://x.com/{u['username']}",
            'username': u['username'],
            'followers': u['followers'],
            'avg_posts_per_week': round(avg, 2)
        })
    formatted.sort(key=lambda x: x['followers'], reverse=True)

    stats = {
        'processing_time_s': round(time.time() - start, 2),
        'total_users_found': data['total_found'],
        'total_users_filtered': len(formatted)
    }
    return {'results': formatted, 'stats': stats}

if __name__ == "__main__":
    print("[green]🚀 CrewAI X Creator Search System[/]")
    if not os.getenv("X_API_KEY"):
        print("[red]❌ X_API_KEY missing in .env[/]")
        exit(1)
    print("[green]✅ Bearer token loaded, proceeding...[/]")

    overall = time.time()
    keywords = generate_keywords_local()
    print(f"[blue]🔑 Keywords generated: {len(keywords)}[/]")

    data = search_users_logic(keywords)
    print(f"[blue]👥 Users discovered (pre-filter): {data['total_found']}[/]")

    output = format_results_logic(data)
    output['stats']['total_processing_time_s'] = round(time.time() - overall, 2)

    with open("output.json", "w") as f:
        json.dump(output, f, indent=2)

    print("[green]✅ Done! See output.json[/]")
    print(f"[yellow]Found {output['stats']['total_users_found']} users, filtered to {output['stats']['total_users_filtered']}[/]")
