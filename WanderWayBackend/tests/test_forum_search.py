from django.contrib.auth import get_user_model
from django.urls import reverse
from rest_framework.test import APITestCase

from WanderWayBackend.models.forum_post_model import ForumPost
from WanderWayBackend.models.route_model import Route


class ForumSearchTests(APITestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(username='forum-traveller')
        self.client.force_authenticate(user=self.user)
        self.route = Route.objects.filter(itinerary__isnull=False).first()
        self.search_url = reverse('search_posts')

    def create_post(self, title, body='A route for testing'):
        return ForumPost.objects.create(route=self.route, author=self.user, title=title, body=body)

    def test_recent_posts_are_limited_to_four_newest(self):
        posts = [self.create_post(f'Recent route {index}') for index in range(6)]

        response = self.client.get(reverse('get_posts'))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            [post['id'] for post in response.data['posts']],
            [post.id for post in posts[-4:][::-1]],
        )

    def test_search_matches_words_across_title_body_and_author(self):
        expected = self.create_post('Lantern walk', 'Follow the hidden riverside path')
        self.create_post('Lantern walk elsewhere', 'Follow the main street')

        response = self.client.get(self.search_url, {'q': '  LANTERN   riverside forum-traveller  '})

        self.assertEqual(response.status_code, 200)
        self.assertEqual([post['id'] for post in response.data['posts']], [expected.id])
        self.assertFalse(response.data['hasMore'])
        self.assertEqual(self.client.get(self.search_url, {'q': ' '}).status_code, 400)

    def test_search_pagination_returns_remaining_results(self):
        posts = [self.create_post(f'Quayside-demo {index}') for index in range(13)][::-1]

        first = self.client.get(self.search_url, {'q': 'quayside-demo'})
        second = self.client.get(self.search_url, {'q': 'quayside-demo', 'page': 2})

        self.assertEqual(first.status_code, 200)
        self.assertEqual(second.status_code, 200)
        self.assertTrue(first.data['hasMore'])
        self.assertFalse(second.data['hasMore'])
        self.assertEqual(
            [post['id'] for post in first.data['posts'] + second.data['posts']],
            [post.id for post in posts],
        )
