import pandas as pd
import numpy as np
from src.utils import haversine_distance, normalize_series, normalize_log_series, normalize_inverse_series
from src.city_coords import CITY_COORDS

class WeekendGetawayRanker:
    # Use the comprehensive dictionary now
    SOURCE_CITIES = CITY_COORDS

    def __init__(self, data_path: str = "data/travel_destinations.csv"):
        """
        Initialize the ranker by loading the dataset.
        """
        self.data_path = data_path
        self.df = self.load_data()

    def load_data(self) -> pd.DataFrame:
        """
        Loads the dataset and normalizes column names.
        """
        try:
            df = pd.read_csv(self.data_path)
            
            # Map new schema headers to internal standard
            # Internal -> External (File)
            # Place_Name -> Name
            # Rating -> Google review rating
            # Reviews -> Number of google review in lakhs (Need to multiply by 100k)
            # City -> City
            # Type -> Type
            
            # Create standardized columns
            df['Place_Name'] = df['Name']
            df['Rating'] = pd.to_numeric(df['Google review rating'], errors='coerce').fillna(0)
            
            # "Number of google review in lakhs" might be string or float. Clean it.
            def clean_reviews(val):
                try:
                    return float(val) * 100000
                except:
                    return 0.0
                    
            df['Reviews'] = df['Number of google review in lakhs'].apply(clean_reviews)
            
            # Enrich with coordinates from City if missing
            # Using our local CITY_COORDS dictionary map
            def get_lat(city):
                return CITY_COORDS.get(city, (0,0))[0]
            
            def get_lon(city):
                return CITY_COORDS.get(city, (0,0))[1]

            if 'Latitude' not in df.columns:
                df['Latitude'] = df['City'].apply(get_lat)
            if 'Longitude' not in df.columns:
                df['Longitude'] = df['City'].apply(get_lon)
                
            # Filter out places we couldn't geocode (Lat/Lon 0,0)
            df = df[(df['Latitude'] != 0) & (df['Longitude'] != 0)]
            
            return df
        except FileNotFoundError:
            raise FileNotFoundError(f"Data file not found at {self.data_path}")
        except Exception as e:
            raise Exception(f"Error loading data: {e}")

    def get_source_cities(self) -> list:
        """Returns sorted list of available source cities."""
        return sorted(list(self.SOURCE_CITIES.keys()))

    def get_source_cities_grouped_by_state(self) -> dict:
        """
        Returns a dictionary mapping State -> List of Cities 
        based on the intersection of SOURCE_CITIES and the dataset.
        """
        # Create a lookup from the dataframe
        if 'State' in self.df.columns and 'City' in self.df.columns:
            # Drop duplicates to get unique city-state pairs
            lookup_df = self.df[['City', 'State']].drop_duplicates()
            # Convert to dictionary: City -> State
            # Note: A city might be listed in multiple states in some messy data, 
            # but drop_duplicates will keep pairs. Dict will keep last one if duplicated keys.
            city_to_state = dict(zip(lookup_df['City'], lookup_df['State']))
        else:
            city_to_state = {}

        grouped = {}
        
        for city in self.SOURCE_CITIES.keys():
            # Find state
            state = city_to_state.get(city, "Other")
            
            # Special manual fix for common mismatches if needed?
            # E.g. "New Delhi" might not be in 'City' column if it's just 'Delhi'
            if city == "New Delhi" and state == "Other":
                 state = "Delhi"
            
            if state not in grouped:
                grouped[state] = []
            grouped[state].append(city)
            
        # Sort states and cities within states
        sorted_grouped = {k: sorted(v) for k, v in sorted(grouped.items())}
        return sorted_grouped

    def rank_destinations(self, 
                          source_city: str, 
                          weight_rating: float = 0.4, 
                          weight_popularity: float = 0.3, 
                          weight_distance: float = 0.3,
                          top_n: int = 12) -> pd.DataFrame:
        """
        Ranks destinations based on source city and weights.
        """
        if source_city not in self.SOURCE_CITIES:
            # Fallback or error
            source_lat, source_lon = (28.6139, 77.2090) # Default Delhi
        else:
            source_lat, source_lon = self.SOURCE_CITIES[source_city]
        
        # Work on a copy
        ranked_df = self.df.copy()
        
        # Filter out the source city itself (e.g. if I am in Delhi, don't show Delhi places as getaway?)
        # User goal: "Weekend Getaway". Usually implies going OUT of city.
        # But maybe they want local spots. Let's keep them but distance will be ~0.
        
        # 1. Calculate Distance
        ranked_df['Distance_km'] = ranked_df.apply(
            lambda row: haversine_distance(source_lat, source_lon, row['Latitude'], row['Longitude']), 
            axis=1
        )
        
        # Filter: Exclude places > 500km (Strict Weekend Feasibility Limit)
        # User Feedback: >1000km is impossible for a 2-day weekend trip.
        # 500km one-way is approx 8-9 hours drive, which is the absolute max for a weekend.
        ranked_df = ranked_df[ranked_df['Distance_km'] <= 500].copy()

        # 2. Normalize Metrics
        ranked_df['Norm_Rating'] = normalize_series(ranked_df['Rating'])
        ranked_df['Norm_Popularity'] = normalize_log_series(ranked_df['Reviews'])
        
        # Use Exponential Decay for distance (k=400km)
        # This aggressively penalizes long distances regardless of dataset min/max
        from src.utils import normalize_exponential_decay
        ranked_df['Norm_Distance_Score'] = normalize_exponential_decay(ranked_df['Distance_km'], k=400)

        # 3. Calculate Final Score
        # Validate and normalize weights to ensure they sum to 1.0
        # This guarantees the Final Score is between 0.0 and 1.0 (0-100%)
        total_weight = weight_rating + weight_popularity + weight_distance
        if total_weight > 0:
            weight_rating /= total_weight
            weight_popularity /= total_weight
            weight_distance /= total_weight
        else:
            # Fallback if all weights are 0 (should not happen in UI but good for safety)
            weight_rating = weight_popularity = weight_distance = 0.33

        ranked_df['Score'] = (
            (weight_rating * ranked_df['Norm_Rating']) +
            (weight_popularity * ranked_df['Norm_Popularity']) +
            (weight_distance * ranked_df['Norm_Distance_Score'])
        )

        # 4. Sort and Filter
        ranked_df = ranked_df.sort_values(by='Score', ascending=False).head(top_n)
        
        return ranked_df.reset_index(drop=True)
