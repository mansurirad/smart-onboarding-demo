"""
DirectDrive Content Engine v5 - Google Search Console Client
Fetches search performance data and rankings
"""

import json
from typing import List, Dict, Any, Optional
from datetime import datetime, timedelta
from pathlib import Path
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from loguru import logger
import os


class SearchConsoleClient:
    """
    Client for Google Search Console API
    Provides search performance, rankings, and SERP data
    """

    def __init__(self):
        """Initialize Search Console client"""
        self.property_url = os.getenv('GOOGLE_SEARCH_CONSOLE_PROPERTY', 'https://directdrivelogistic.com')
        self._authenticate()

    def _authenticate(self):
        """Authenticate with Search Console API using OAuth2 credentials"""
        try:
            # Load OAuth2 credentials from workspace token
            credentials_file = os.getenv('GOOGLE_SHEETS_CREDENTIALS_FILE', 'google_workspace_token.json')

            with open(credentials_file, 'r') as f:
                token_data = json.load(f)

            creds = Credentials(
                token=token_data.get('token'),
                refresh_token=token_data.get('refresh_token'),
                token_uri=token_data.get('token_uri'),
                client_id=token_data.get('client_id'),
                client_secret=token_data.get('client_secret'),
                scopes=token_data.get('scopes')
            )

            # Build Search Console service
            self.service = build('searchconsole', 'v1', credentials=creds)
            logger.info("Google Search Console API authenticated successfully")

        except Exception as e:
            logger.error(f"Failed to authenticate with Search Console API: {str(e)}")
            self.service = None

    def get_top_queries(
        self,
        days: int = 28,
        limit: int = 100,
        min_impressions: int = 10
    ) -> List[Dict[str, Any]]:
        """
        Get top performing search queries

        Args:
            days: Number of days to look back
            limit: Maximum number of queries to return
            min_impressions: Minimum impressions to include

        Returns:
            List of dictionaries with query data:
            - query: Search query text
            - clicks: Number of clicks
            - impressions: Number of impressions
            - ctr: Click-through rate (0-1)
            - position: Average SERP position
        """
        if not self.service:
            logger.warning("Search Console API not available")
            return []

        try:
            end_date = datetime.now().date()
            start_date = end_date - timedelta(days=days)

            request_body = {
                'startDate': start_date.strftime('%Y-%m-%d'),
                'endDate': end_date.strftime('%Y-%m-%d'),
                'dimensions': ['query'],
                'rowLimit': limit,
                'startRow': 0
            }

            response = self.service.searchanalytics().query(
                siteUrl=self.property_url,
                body=request_body
            ).execute()

            queries = []

            if 'rows' in response:
                for row in response['rows']:
                    impressions = row.get('impressions', 0)

                    if impressions >= min_impressions:
                        queries.append({
                            'query': row['keys'][0],
                            'clicks': row.get('clicks', 0),
                            'impressions': impressions,
                            'ctr': row.get('ctr', 0),
                            'position': row.get('position', 0)
                        })

                logger.info(f"Retrieved {len(queries)} top queries from last {days} days")

            return queries

        except Exception as e:
            logger.error(f"Failed to fetch top queries: {str(e)}")
            return []

    def get_page_performance(
        self,
        url: str,
        days: int = 28
    ) -> Dict[str, Any]:
        """
        Get performance metrics for a specific page

        Args:
            url: Full URL of the page
            days: Number of days to look back

        Returns:
            Dictionary with performance metrics:
            - clicks: Total clicks
            - impressions: Total impressions
            - ctr: Average CTR
            - position: Average position
            - top_queries: List of top queries for this page
        """
        if not self.service:
            logger.warning("Search Console API not available")
            return {}

        try:
            end_date = datetime.now().date()
            start_date = end_date - timedelta(days=days)

            # Get overall page metrics
            request_body = {
                'startDate': start_date.strftime('%Y-%m-%d'),
                'endDate': end_date.strftime('%Y-%m-%d'),
                'dimensionFilterGroups': [{
                    'filters': [{
                        'dimension': 'page',
                        'expression': url
                    }]
                }]
            }

            response = self.service.searchanalytics().query(
                siteUrl=self.property_url,
                body=request_body
            ).execute()

            metrics = {
                'clicks': 0,
                'impressions': 0,
                'ctr': 0,
                'position': 0,
                'top_queries': []
            }

            if 'rows' in response and len(response['rows']) > 0:
                row = response['rows'][0]
                metrics['clicks'] = row.get('clicks', 0)
                metrics['impressions'] = row.get('impressions', 0)
                metrics['ctr'] = row.get('ctr', 0)
                metrics['position'] = row.get('position', 0)

            # Get top queries for this page
            request_body['dimensions'] = ['query']
            request_body['rowLimit'] = 10

            response = self.service.searchanalytics().query(
                siteUrl=self.property_url,
                body=request_body
            ).execute()

            if 'rows' in response:
                for row in response['rows']:
                    metrics['top_queries'].append({
                        'query': row['keys'][0],
                        'clicks': row.get('clicks', 0),
                        'impressions': row.get('impressions', 0),
                        'position': row.get('position', 0)
                    })

            logger.info(f"Retrieved performance metrics for: {url}")
            return metrics

        except Exception as e:
            logger.error(f"Failed to fetch page performance: {str(e)}")
            return {}

    def get_keyword_rankings(
        self,
        keyword: str,
        days: int = 28
    ) -> Dict[str, Any]:
        """
        Get ranking data for a specific keyword

        Args:
            keyword: Target keyword
            days: Number of days to look back

        Returns:
            Dictionary with ranking data:
            - keyword: Search keyword
            - position: Average position
            - clicks: Total clicks
            - impressions: Total impressions
            - ctr: Click-through rate
            - top_pages: Pages ranking for this keyword
        """
        if not self.service:
            logger.warning("Search Console API not available")
            return {}

        try:
            end_date = datetime.now().date()
            start_date = end_date - timedelta(days=days)

            request_body = {
                'startDate': start_date.strftime('%Y-%m-%d'),
                'endDate': end_date.strftime('%Y-%m-%d'),
                'dimensions': ['query', 'page'],
                'dimensionFilterGroups': [{
                    'filters': [{
                        'dimension': 'query',
                        'expression': keyword,
                        'operator': 'contains'
                    }]
                }],
                'rowLimit': 10
            }

            response = self.service.searchanalytics().query(
                siteUrl=self.property_url,
                body=request_body
            ).execute()

            ranking_data = {
                'keyword': keyword,
                'position': 0,
                'clicks': 0,
                'impressions': 0,
                'ctr': 0,
                'top_pages': []
            }

            if 'rows' in response:
                # Aggregate metrics across all pages
                total_clicks = sum(row.get('clicks', 0) for row in response['rows'])
                total_impressions = sum(row.get('impressions', 0) for row in response['rows'])
                avg_position = sum(row.get('position', 0) for row in response['rows']) / len(response['rows'])

                ranking_data['clicks'] = total_clicks
                ranking_data['impressions'] = total_impressions
                ranking_data['position'] = avg_position
                ranking_data['ctr'] = total_clicks / total_impressions if total_impressions > 0 else 0

                # Extract top pages
                for row in response['rows']:
                    ranking_data['top_pages'].append({
                        'url': row['keys'][1],  # Second dimension is page
                        'position': row.get('position', 0),
                        'clicks': row.get('clicks', 0),
                        'impressions': row.get('impressions', 0)
                    })

                logger.info(f"Retrieved ranking data for keyword: {keyword}")

            return ranking_data

        except Exception as e:
            logger.error(f"Failed to fetch keyword rankings: {str(e)}")
            return {}

    def get_all_published_articles_performance(
        self,
        days: int = 28
    ) -> List[Dict[str, Any]]:
        """
        Get performance metrics for all published articles

        Args:
            days: Number of days to look back

        Returns:
            List of dictionaries with article performance:
            - url: Article URL
            - clicks: Total clicks
            - impressions: Total impressions
            - ctr: Click-through rate
            - position: Average position
        """
        if not self.service:
            logger.warning("Search Console API not available")
            return []

        try:
            end_date = datetime.now().date()
            start_date = end_date - timedelta(days=days)

            request_body = {
                'startDate': start_date.strftime('%Y-%m-%d'),
                'endDate': end_date.strftime('%Y-%m-%d'),
                'dimensions': ['page'],
                'rowLimit': 1000,
                'startRow': 0
            }

            response = self.service.searchanalytics().query(
                siteUrl=self.property_url,
                body=request_body
            ).execute()

            articles = []

            if 'rows' in response:
                for row in response['rows']:
                    url = row['keys'][0]

                    # Only include article pages (not homepage, category pages, etc.)
                    if url != self.property_url and url != f"{self.property_url}/":
                        articles.append({
                            'url': url,
                            'clicks': row.get('clicks', 0),
                            'impressions': row.get('impressions', 0),
                            'ctr': row.get('ctr', 0),
                            'position': row.get('position', 0)
                        })

                logger.info(f"Retrieved performance for {len(articles)} articles")

            return articles

        except Exception as e:
            logger.error(f"Failed to fetch article performance: {str(e)}")
            return []

    def analyze_competitors(
        self,
        keyword: str,
        days: int = 28
    ) -> Dict[str, Any]:
        """
        Analyze competitor rankings for a keyword

        Args:
            keyword: Target keyword
            days: Number of days to look back

        Returns:
            Dictionary with competitor analysis:
            - your_position: Your average position
            - your_clicks: Your clicks
            - total_impressions: Total impressions for keyword
            - competitors: List of competing pages
        """
        ranking_data = self.get_keyword_rankings(keyword, days)

        analysis = {
            'your_position': ranking_data.get('position', 0),
            'your_clicks': ranking_data.get('clicks', 0),
            'total_impressions': ranking_data.get('impressions', 0),
            'competitors': []
        }

        # Note: Search Console doesn't provide competitor data directly
        # This would need to be combined with SERP API data
        logger.info("For full competitor analysis, combine with SERP API data")

        return analysis

    def inspect_url(self, url: str) -> Dict[str, Any]:
        """
        Use URL Inspection API to get indexing status for a URL.

        This tells you WHY Google isn't indexing a page:
        - "Discovered - currently not indexed"
        - "Crawl error"
        - "Duplicate content"
        - etc.

        Args:
            url: The URL to inspect

        Returns:
            Dictionary with inspection results including:
            - verdict: Overall indexing verdict
            - coverage_state: Why the URL is/isn't indexed
            - lastCrawlTime: When Googlebot last crawled
            - pageFetchState: If the page was fetchable
            - crawledAs: Mobile or Desktop
        """
        if not self.service:
            logger.warning("Search Console API not available")
            return {'error': 'Search Console API not available'}

        # Try both URL-prefix and domain property formats
        property_formats = [
            self.property_url,  # URL-prefix: https://directdrivelogistic.com
            f"sc-domain:{self.property_url.replace('https://', '').replace('http://', '').rstrip('/')}"  # Domain: sc-domain:directdrivelogistic.com
        ]

        last_error = None
        response = None

        for site_url in property_formats:
            try:
                request = {
                    'inspectionUrl': url,
                    'siteUrl': site_url
                }

                logger.info(f"Inspecting URL: {url} with property: {site_url}")
                response = self.service.urlInspection().index().inspect(body=request).execute()
                # If we get here, it worked - break out
                break
            except Exception as e:
                last_error = e
                logger.warning(f"URL Inspection failed with property {site_url}: {str(e)}")
                continue
        else:
            # All property formats failed - return error
            error_msg = str(last_error) if last_error else "No valid property format found"
            logger.error(f"URL Inspection failed for {url}: {error_msg}")
            return {
                'url': url,
                'error': error_msg,
                'verdict': 'ERROR',
                'explanation': f'Failed to inspect URL: {error_msg}'
            }

        # Success - parse the response
        try:
            result = response.get('inspectionResult', {})
            index_status = result.get('indexStatusResult', {})

            # Parse the response into a user-friendly format
            inspection_result = {
                'url': url,
                'verdict': index_status.get('verdict', 'UNKNOWN'),
                'coverage_state': index_status.get('coverageState', 'UNKNOWN'),
                'robotsTxtState': index_status.get('robotsTxtState'),
                'indexingState': index_status.get('indexingState'),
                'lastCrawlTime': index_status.get('lastCrawlTime'),
                'pageFetchState': index_status.get('pageFetchState'),
                'crawledAs': index_status.get('crawledAs'),
                'googleCanonical': index_status.get('googleCanonical'),
                'userCanonical': index_status.get('userCanonical'),
                'referringUrls': index_status.get('referringUrls', []),
                # Human readable explanation
                'explanation': self._get_coverage_explanation(index_status.get('coverageState', ''))
            }

            logger.info(f"URL Inspection result: {inspection_result['verdict']} - {inspection_result['coverage_state']}")
            return inspection_result

        except Exception as e:
            logger.error(f"Failed to parse inspection result for {url}: {str(e)}")
            return {
                'url': url,
                'error': str(e),
                'verdict': 'ERROR',
                'explanation': f'Failed to parse URL inspection result: {str(e)}'
            }

    def _get_coverage_explanation(self, coverage_state: str) -> str:
        """Convert GSC coverage state codes into human-readable explanations"""
        explanations = {
            'Submitted and indexed': '✅ This page is indexed and appears in search results.',
            'Indexed, not submitted in sitemap': '✅ Indexed but not in your sitemap. Consider adding it.',
            'Crawled - currently not indexed': '⚠️ Google crawled this but chose NOT to index it. Usually a quality issue.',
            'Discovered - currently not indexed': '⚠️ Google found this URL but hasn\'t crawled it yet. Low priority in queue.',
            'Excluded by noindex tag': '🚫 Page has a noindex tag. Remove it if you want indexing.',
            'Blocked by robots.txt': '🚫 robots.txt is blocking Googlebot. Check your robots.txt file.',
            'URL is unknown to Google': '❓ Google has never seen this URL. Submit it in GSC.',
            'Redirect': '↪️ This URL redirects. The destination may be indexed instead.',
            'Duplicate, submitted URL not selected as canonical': '🔄 Google chose a different URL as canonical.',
            'Duplicate without user-selected canonical': '🔄 Duplicate content detected. Set a canonical tag.',
            'Soft 404': '⚠️ Page returns 200 but Google thinks it\'s an error page.',
            'Not found (404)': '❌ Page returns 404 error.',
            'Server error (5xx)': '❌ Server error when Google tried to access.',
            'Blocked due to unauthorized request (401)': '🔐 Authentication required. Googlebot can\'t access.',
            'Blocked due to access forbidden (403)': '🔐 Access forbidden. Check server permissions.',
        }
        return explanations.get(coverage_state, f'ℹ️ Status: {coverage_state}')
