import random
from rest_framework import serializers
from rest_framework import request

from WanderWayBackend.lib import get_route_pois
from WanderWayBackend.models.forum_post_model import ForumPost
from WanderWayBackend.models.poi_model import POI
from WanderWayBackend.views.route.lib import get_route_travel_notice


class POISerializer(serializers.ModelSerializer):
    attributions = serializers.JSONField(read_only=True)

    class Meta:
        model = POI
        fields = ['id', 'name', 'description', 'latitude', 'longitude', 'attributions']


class ForumPostSerializer(serializers.ModelSerializer):
    author = serializers.CharField(source='author.username', read_only=True)
    random_poi_id = serializers.SerializerMethodField()  # Use SerializerMethodField
    route_travel_notice = serializers.SerializerMethodField()

    def get_route_travel_notice(self, obj):
        return get_route_travel_notice(obj.route)

    def get_random_poi_id(self, obj):

        pois, status = get_route_pois(obj.route)
        if not pois:
            return 1
        return random.choice(pois).id

    class Meta:
        model = ForumPost
        fields = [
            'id', 'title', 'rating', 'body', 'author', 'created_at', 'route', 'random_poi_id',
            'route_travel_notice',
        ]


class ForumPostDetailSerializer(ForumPostSerializer):
    route_poi_ids = serializers.SerializerMethodField()

    def get_route_poi_ids(self, obj):
        itinerary = obj.route.itinerary
        if itinerary is not None:
            return itinerary['poi_ids']
        pois, _ = get_route_pois(obj.route)
        return [poi.id for poi in pois or []]

    class Meta(ForumPostSerializer.Meta):
        fields = [*ForumPostSerializer.Meta.fields, 'route_poi_ids']
