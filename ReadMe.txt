Server is running locally under http://127.0.0.1:8000/
User can access the UI and maintain it's lists of devices:
Add\Delete\View\Edit\DW CSV


How to run tests:
#BE tests
python -m pytest test_regression.py -m ui --headed --slowmo 500
#UI Tests
python -m pytest test_regression.py -m ui --headed --slowmo 500

#Run both in 1 shot
python -m pytest test_regression.py -v --headed --slowmo 500